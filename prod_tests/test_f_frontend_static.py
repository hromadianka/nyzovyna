import re

from .helpers import BASE_DIR, TEMPLATES_DIR, Base, html_of, mk_article, mk_comment, seed_site

PAGES = ['/', '/all', '/about-us', '/authors', '/authors/author-1', '/category/root/', '/article/seed-0/',
         '/search/?q=Title', '/login/']
SCRIPT_TARGETS = ['.burger-icon', '.menu', '.dropbtn', '.dropdown-content',
                  'header', 'main']


def has_target(html, target):
    if target.startswith('#'):
        return f'id="{target[1:]}"' in html
    if target.startswith('.'):
        return re.search(rf'class="[^"]*\b{re.escape(target[1:])}\b', html) is not None
    return f'<{target}' in html


class ScriptTargetTests(Base):
    def setUp(self):
        super().setUp()
        seed_site(3)
        mk_comment(__import__('app.models', fromlist=['Article']).Article.objects.get(slug='seed-0'))

    def test_every_element_used_by_base_scripts_exists_on_every_page(self):
        for url in PAGES:
            html = html_of(self.get_ok(url))
            for target in SCRIPT_TARGETS:
                with self.subTest(url=url, target=target):
                    self.assertTrue(has_target(html, target))

    def test_base_scripts_guard_against_missing_elements(self):
        base = (TEMPLATES_DIR / 'base.html').read_text(encoding='utf-8')
        for element in ['themeToggle', 'ticker']:
            with self.subTest(element=element):
                pattern = rf"getElementById\(['\"]{element}['\"]\)"
                for match in re.finditer(pattern, base):
                    window = base[match.start():match.start() + 140]
                    self.assertTrue('?.' in window or 'if (' in base[max(0, match.start() - 60):match.start()],
                                    f'unguarded access to {element}')

    def test_header_margin_script_guards_missing_ticker(self):
        base = (TEMPLATES_DIR / 'base.html').read_text(encoding='utf-8')
        body = base.split('function updateHeaderMargin', 1)[1].split('}', 1)[0]
        self.assertRegex(body, r'if\s*\(\s*!?ticker|ticker\s*\?|ticker\s*&&')


    def test_ids_referenced_by_inline_handlers_exist(self):
        html = html_of(self.get_ok('/article/seed-0/'))
        for ident in set(re.findall(r"toggleReplyForm\('([^']+)'\)", html)):
            with self.subTest(ident=ident):
                self.assertIn(f'id="reply-form-{ident}"', html)

    def test_toggle_reply_form_function_is_defined(self):
        html = html_of(self.get_ok('/article/seed-0/'))
        self.assertIn('function toggleReplyForm', html + (BASE_DIR / 'static' / 'style.css').read_text(encoding='utf-8'))


    def test_editor_is_served_from_the_site_and_loaded_only_where_used(self):
        # The GPL licence key is not accepted for the vendor's CDN, so no template may point there.
        for path in sorted(TEMPLATES_DIR.glob('*.html')):
            text = path.read_text(encoding='utf-8-sig')
            with self.subTest(template=path.name):
                self.assertNotIn('cdn.ckeditor.com', text)
        base = (TEMPLATES_DIR / 'base.html').read_text(encoding='utf-8')
        self.assertNotIn('ckeditor_head.html', base)
        for name in ('edit_article', 'editor-cabinet', 'book_edit', 'books_cabinet'):
            with self.subTest(page=name):
                self.assertIn("{% include 'ckeditor_head.html' %}",
                              (TEMPLATES_DIR / f'{name}.html').read_text(encoding='utf-8-sig'))

    def test_editor_files_exist_in_static(self):
        head = (TEMPLATES_DIR / 'ckeditor_head.html').read_text(encoding='utf-8')
        for path in re.findall(r"\{% static '([^']+)' %\}", head):
            with self.subTest(file=path):
                self.assertTrue((BASE_DIR / 'static' / path).is_file())

    def test_vendored_editor_files_do_not_point_at_source_maps(self):
        # The .map files are not shipped, and the manifest storage used in production fails collectstatic on a
        # sourceMappingURL whose target is missing; strip that comment when the vendored build is updated.
        for path in sorted((BASE_DIR / 'static' / 'vendor').rglob('*')):
            if path.suffix in ('.js', '.css'):
                with self.subTest(file=path.name):
                    self.assertNotIn('sourceMappingURL', path.read_text(encoding='utf-8'))

    def test_templates_use_https_for_external_resources(self):
        for path in sorted(TEMPLATES_DIR.glob('*.html')):
            with self.subTest(template=path.name):
                self.assertEqual(re.findall(r'(?:src|href)="(http://[^"]+)"', path.read_text(encoding='utf-8-sig')), [])


    def test_css_file_has_no_missing_closing_braces(self):
        css = (BASE_DIR / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertEqual(css.count('{'), css.count('}'))

    def test_background_images_use_static_urls_through_manifest(self):
        for name in ['index.html', 'category.html']:
            text = (TEMPLATES_DIR / name).read_text(encoding='utf-8-sig')
            with self.subTest(template=name):
                self.assertNotIn("url('/static/", text)

    def test_menu_links_are_keyboard_reachable_submenu(self):
        html = html_of(self.get_ok('/'))
        self.assertIn('aria-haspopup', html)

    def test_mobile_menu_toggle_state_is_exposed(self):
        self.assertIn('aria-expanded', html_of(self.get_ok('/')))


class CabinetCardMarkupTests(Base):
    def test_cabinet_card_titles_do_not_nest_a_paragraph_inside_the_heading(self):
        self.login()
        mk_article('card', name='Line one\nLine two', published=False)
        html = html_of(self.get_ok('/editor-cabinet'))
        self.assertNotRegex(html, r'<h3>\s*<a[^>]*>\s*<p>')

    def test_cabinet_card_image_keeps_its_height_in_css(self):
        css = (BASE_DIR / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertIn('.card-content .card-image', css)


class CardHeadingStyleTests(Base):
    def test_card_heading_rules_cover_the_h2_used_in_cards(self):
        css = (BASE_DIR / 'static' / 'style.css').read_text(encoding='utf-8')
        for rule in ('.card-text h2, .card-text h2 a', '.article-card:hover h2 a', '.article-author h2 a'):
            with self.subTest(rule=rule):
                self.assertIn(rule, css)
