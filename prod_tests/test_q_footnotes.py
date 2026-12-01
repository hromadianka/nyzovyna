from django.test import SimpleTestCase
from django.utils import translation

from app.footnotes import render_footnotes
from app.models import Article
from app.sanitize import sanitize_html

from .helpers import Base, html_of, mk_article, mk_author


def marker(note):
    return f'<sup class="footnote" data-note="{note}"></sup>'


class SanitizerFootnoteTests(SimpleTestCase):
    def test_note_text_survives_on_the_footnote_marker(self):
        self.assertEqual(sanitize_html(marker('Прим. перекл.')), marker('Прим. перекл.'))

    def test_note_attribute_is_dropped_from_other_tags(self):
        self.assertEqual(sanitize_html('<p data-note="x">a</p>'), '<p>a</p>')

    def test_markup_in_a_note_stays_text(self):
        self.assertEqual(sanitize_html(marker('&quot;&gt;&lt;script&gt;')), marker('&quot;&gt;&lt;script&gt;'))

    def test_markup_breaking_out_of_the_attribute_is_not_kept(self):
        self.assertNotIn('<script', sanitize_html(marker('"><script>alert(1)</script>')))


class RenderFootnotesTests(SimpleTestCase):
    def test_text_without_footnotes_is_returned_as_it_came(self):
        html = '<p>a &amp; b<sup>2</sup></p><ul><li>x</li></ul>'
        self.assertEqual(render_footnotes(html), html)

    def test_marker_becomes_a_numbered_button_and_the_note_follows_the_block(self):
        # The language is pinned: the name of the marker is translated, and a request made by an earlier test
        # leaves its language active.
        with translation.override('ua'):
            rendered = render_footnotes(f'<p>a{marker("Нотатка")} b</p><p>c</p>')
        self.assertEqual(
            rendered,
            '<p><span class="footnote-anchor">a<button type="button" class="footnote-ref" aria-label="Примітка 1" '
            'aria-controls="fn-1" aria-expanded="false">1</button></span> b</p>'
            '<div class="footnote-notes"><aside class="footnote-note" id="fn-1" role="note" hidden>'
            '<span class="footnote-number">1</span>Нотатка</aside></div><p>c</p>')

    def test_marker_is_named_in_the_language_of_the_page(self):
        # A bare number says nothing to a screen reader; the name tells what the button opens.
        with translation.override('en'):
            self.assertIn('aria-label="Note 2"', render_footnotes(f'<p>a{marker("x")} b{marker("y")}</p>'))

    def test_notes_of_one_block_share_one_group(self):
        rendered = render_footnotes(f'<p>a{marker("one")} b{marker("two")}</p><p>c</p>')
        self.assertEqual(rendered.count('<div class="footnote-notes">'), 1)
        self.assertIn('>one</aside><aside', rendered)
        self.assertTrue(rendered.endswith('>two</aside></div><p>c</p>'))

    def test_marker_is_bound_to_the_word_before_it_so_a_line_cannot_break_between_them(self):
        rendered = render_footnotes(f'<p>Перший абзац{marker("n")} далі</p>')
        self.assertTrue(rendered.startswith('<p>Перший <span class="footnote-anchor">абзац<button'))

    def test_punctuation_before_the_marker_stays_with_it(self):
        self.assertIn('<span class="footnote-anchor">текст.<button', render_footnotes(f'<p>і далі текст.{marker("n")}</p>'))

    def test_marker_after_a_space_or_a_tag_has_nothing_to_bind(self):
        for html in (f'<p>a {marker("n")}</p>', f'<p><em>a</em>{marker("n")}</p>'):
            with self.subTest(html=html):
                self.assertNotIn('footnote-anchor', render_footnotes(html))

    def test_notes_are_numbered_through_the_whole_text_and_kept_in_order(self):
        rendered = render_footnotes(f'<p>{marker("one")}{marker("two")}</p><p>{marker("three")}</p>')
        self.assertEqual(rendered.count('class="footnote-ref"'), 3)
        self.assertLess(rendered.index('id="fn-1"'), rendered.index('id="fn-2"'))
        self.assertLess(rendered.index('id="fn-2"'), rendered.rindex('<p><button'))
        self.assertTrue(rendered.endswith('>three</aside></div>'))

    def test_note_inside_a_list_follows_the_whole_list(self):
        rendered = render_footnotes(f'<ul><li>a{marker("n")}</li><li>b</li></ul>')
        self.assertTrue(rendered.endswith('</li></ul><div class="footnote-notes"><aside class="footnote-note" id="fn-1" '
                                          'role="note" hidden><span class="footnote-number">1</span>n</aside></div>'))

    def test_note_text_is_escaped(self):
        self.assertIn('>&lt;b&gt; &amp; c</aside>', render_footnotes(f'<p>{marker("&lt;b&gt; &amp; c")}</p>'))

    def test_marker_without_text_is_dropped(self):
        self.assertEqual(render_footnotes('<p>a<sup class="footnote" data-note=""></sup></p>'), '<p>a</p>')

    def test_plain_superscript_is_left_alone(self):
        html = '<p>x<sup>2</sup></p>'
        self.assertEqual(render_footnotes(html), html)


class ArticlePageFootnoteTests(Base):
    def test_article_page_shows_the_marker_and_its_note(self):
        mk_article('with-note', authors=[mk_author()], text=f'<p>text{marker("Прим. перекл.")}</p>')
        html = html_of(self.get_ok('/article/with-note/'))
        self.assertIn('class="footnote-ref"', html)
        self.assertIn('Прим. перекл.</aside>', html)


class PublishKeepsFootnotesTests(Base):
    def test_a_published_article_keeps_its_footnote_marker(self):
        self.login()
        author = mk_author()
        text = f'<p>text{marker("Прим. перекл.")}</p>'
        self.client.post('/publish', {'article_name': 'З приміткою', 'article_text': text, 'language': 'ua',
                                      'article_author': str(author.id), 'publish_option': 'now'})
        self.assertEqual(Article.objects.get(name='З приміткою').text, text)
