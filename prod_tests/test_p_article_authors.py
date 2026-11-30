import re

from django.db import connection, migrations
from django.test.utils import CaptureQueriesContext

from app.models import Article, ArticleAuthor, Author

from .helpers import BASE_DIR, Base, mk_article, mk_author


def article_payload(*authors, **over):
    data = {'article_name': 'Нова стаття', 'article_text': '<p>text</p>', 'language': 'ua',
            'article_author': [str(a.id) for a in authors], 'publish_option': 'now'}
    data.update(over)
    return data


def names(article):
    return [a.slug for a in Article.objects.with_authors().get(pk=article.pk).ordered_authors]


class ArticleAuthorModelTests(Base):
    def test_authors_keep_the_order_they_were_given_in(self):
        first, second, third = mk_author('a1'), mk_author('a2'), mk_author('a3')
        article = mk_article('x', authors=[third, first, second])
        self.assertEqual(names(article), ['a3', 'a1', 'a2'])

    def test_setting_authors_again_replaces_them_and_their_order(self):
        first, second, third = mk_author('a1'), mk_author('a2'), mk_author('a3')
        article = mk_article('x', authors=[first, second])
        article.set_authors([third, first])
        self.assertEqual(names(article), ['a3', 'a1'])
        self.assertEqual(ArticleAuthor.objects.filter(article=article).count(), 2)

    def test_the_first_author_is_kept_in_the_old_field_for_a_rollback(self):
        first, second = mk_author('a1'), mk_author('a2')
        article = mk_article('x', authors=[second, first])
        article.refresh_from_db()
        self.assertEqual(article.author_id, second.pk)

    def test_deleting_an_author_keeps_the_article(self):
        first, second = mk_author('a1'), mk_author('a2')
        article = mk_article('x', authors=[first, second])
        first.delete()
        self.assertEqual(names(article), ['a2'])

    def test_author_page_lists_a_co_written_article_once(self):
        first, second, solo = mk_author('a1'), mk_author('a2'), mk_author('a3')
        mk_article('shared', authors=[first, second])
        mk_article('alone', authors=[solo])
        per_card = self.client.get('/authors/a3').content.decode().count('/article/alone/')
        html = self.client.get('/authors/a2').content.decode()
        self.assertEqual(html.count('/article/shared/'), per_card)


class ArticleAuthorFormTests(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.a1, self.a2, self.a3 = mk_author('a1'), mk_author('a2'), mk_author('a3')

    def test_publish_keeps_the_order_chosen_by_the_editor(self):
        self.client.post('/publish', article_payload(self.a3, self.a1, self.a2))
        self.assertEqual(names(Article.objects.get()), ['a3', 'a1', 'a2'])

    def test_edit_reorders_and_drops_authors(self):
        article = mk_article('x', authors=[self.a1, self.a2, self.a3])
        payload = article_payload(self.a2, self.a1, article_slug='x')
        response = self.client.post('/article/x/edit/', payload)
        self.assertEqual(response.status_code, 302, response.content[:300])
        self.assertEqual(names(article), ['a2', 'a1'])

    def test_a_repeated_author_is_kept_once(self):
        self.client.post('/publish', article_payload(self.a1, self.a2, self.a1))
        self.assertEqual(names(Article.objects.get()), ['a1', 'a2'])

    def test_bad_author_lists_are_refused(self):
        cases = {
            'none': article_payload(),
            'not a uuid': article_payload(self.a1, article_author=[str(self.a1.id), 'nonsense']),
            'unknown uuid': article_payload(article_author=['00000000-0000-0000-0000-000000000000']),
            'too many': article_payload(*[mk_author(f'm{i}') for i in range(11)]),
        }
        for case, payload in cases.items():
            with self.subTest(case=case):
                response = self.client.post('/publish', payload)
                self.assertEqual(response.status_code, 400)
                self.assertFalse(Article.objects.exists())

    def test_edit_form_shows_the_chosen_authors_in_order(self):
        mk_article('x', authors=[self.a3, self.a1])
        html = self.client.get('/article/x/edit/').content.decode()
        chosen = re.findall(r'name="article_author" value="([^"]+)"', html)
        self.assertEqual(chosen, [str(self.a3.id), str(self.a1.id)])

    def test_the_rendered_form_posts_authors_back_in_order(self):
        # Fields come from the page the editor sees, so a template that drops or reorders them fails here.
        mk_article('x', authors=[self.a2, self.a3])
        html = self.client.get('/article/x/edit/').content.decode()
        action = re.search(r'<form method="POST" action="([^"]+)" enctype', html).group(1)
        chosen = re.findall(r'name="article_author" value="([^"]+)"', html)
        response = self.client.post(action, article_payload(article_author=chosen, article_slug='x'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(names(Article.objects.get()), ['a2', 'a3'])

    def test_author_names_are_not_put_into_the_page_script(self):
        # The script moves rendered rows; an author name inside it would be an XSS sink.
        Author.objects.filter(pk=self.a1.pk).update(name_ua='</script><b>x</b>')
        html = self.client.get('/publish').content.decode()
        self.assertNotIn('</script><b>x</b>', html)


class ArticlePageAuthorTests(Base):
    def test_every_author_is_shown_in_order_with_microdata(self):
        first, second = mk_author('a1'), mk_author('a2')
        mk_article('x', authors=[second, first])
        html = self.client.get('/article/x/').content.decode()
        self.assertEqual(re.findall(r'<meta itemprop="author" content="([^"]+)">', html), ['Ua a2', 'Ua a1'])
        self.assertLess(html.index('/authors/a2'), html.index('/authors/a1'))

    def test_queries_do_not_grow_with_the_number_of_authors(self):
        mk_article('one', authors=[mk_author('s1')])
        mk_article('many', authors=[mk_author(f'm{i}') for i in range(6)])
        counts = []
        for slug in ('one', 'many'):
            self.client.get(f'/article/{slug}/')
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(f'/article/{slug}/')
            counts.append(len(ctx.captured_queries))
        self.assertEqual(counts[0], counts[1])


class CopyAuthorsMigrationTests(Base):
    def copy(self):
        from importlib import import_module
        from django.apps import apps
        import_module('app.migrations.0018_copy_article_authors').copy_authors(apps, None)

    def test_every_article_gets_its_author_once_and_first(self):
        author = mk_author('a1')
        article = mk_article('x')
        Article.objects.filter(pk=article.pk).update(author=author)
        self.copy()
        self.copy()
        self.assertEqual(list(ArticleAuthor.objects.values_list('article_id', 'author_id', 'order')),
                         [(article.pk, author.pk, 0)])

    def operations(self, name):
        from importlib import import_module
        return import_module(f'app.migrations.{name}').Migration.operations

    def test_schema_and_data_are_separate_migrations(self):
        # MySQL cannot roll a failed migration back: with both in one, a failed copy leaves the new table behind and the
        # retry stops on "table exists", while a copy of its own can simply run again.
        self.assertFalse(any(isinstance(op, migrations.RunPython) for op in self.operations('0017_articleauthor')))
        data = self.operations('0018_copy_article_authors')
        self.assertTrue(data and all(isinstance(op, migrations.RunPython) for op in data))


class AuthorPickerMarkupTests(Base):
    def setUp(self):
        super().setUp()
        self.login()
        mk_article('x', authors=[mk_author('a1')])
        self.html = self.client.get('/article/x/edit/').content.decode()

    def test_rows_are_cloned_with_import_node(self):
        # MDN: template content belongs to another document, so it is cloned in the calling one with importNode.
        self.assertIn('document.importNode(', self.html)
        self.assertNotIn('firstElementChild.cloneNode', self.html)

    def test_the_row_layout_is_in_an_inner_block_not_on_the_list_item(self):
        # A flex <li> loses its list marker; the inner block keeps the native numbering of the <ol>.
        self.assertRegex(self.html, r'<li class="author-pick">\s*<div class="author-pick-row">')

    def test_stylesheet_does_not_fake_the_numbering(self):
        css = (BASE_DIR / 'static' / 'style.css').read_text(encoding='utf-8')
        rule = re.search(r'\.author-pick \{([^}]*)\}', css).group(1)
        self.assertNotIn('flex', rule)
        self.assertNotIn('counter', css)


class AuthorPickerSafetyTests(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.author = mk_author('a1')
        self.html = self.client.get('/publish').content.decode()

    def test_the_browser_refuses_to_send_a_form_without_authors(self):
        # A server-side refusal re-renders the form empty, so a forgotten author used to cost the whole typed article.
        self.assertIn("setCustomValidity('Додайте хоча б одного автора.')", self.html)
        self.assertIn("addEventListener('submit'", self.html)

    def test_an_author_is_added_by_a_button_not_by_moving_through_the_list(self):
        # Arrow keys on a closed select fire `change` in some browsers; adding on change would add every author passed.
        self.assertIn('id="author_add"', self.html)
        self.assertNotIn("choice.addEventListener('change'", self.html)

    def test_an_empty_author_list_gets_its_own_message(self):
        response = self.client.post('/publish', article_payload())
        self.assertContains(response, 'Додайте хоча б одного автора.', status_code=400)


class LegacyAuthorFallbackTests(Base):
    """An article saved by the previous release during the rollout has the old field only."""

    def legacy_article(self):
        author = mk_author('old')
        article = mk_article('legacy')
        Article.objects.filter(pk=article.pk).update(author=author)
        return article, author

    def test_article_page_still_shows_the_author(self):
        self.legacy_article()
        html = self.client.get('/article/legacy/').content.decode()
        self.assertEqual(re.findall(r'<meta itemprop="author" content="([^"]+)">', html), ['Ua old'])
        self.assertIn('/authors/old', html)

    def test_edit_form_starts_from_that_author(self):
        self.login()
        _, author = self.legacy_article()
        html = self.client.get('/article/legacy/edit/').content.decode()
        self.assertEqual(re.findall(r'name="article_author" value="([^"]+)"', html), [str(author.id)])

    def test_author_page_still_lists_the_article(self):
        self.legacy_article()
        self.assertIn('/article/legacy/', self.client.get('/authors/old').content.decode())

    def test_links_win_over_the_old_field(self):
        first, second = mk_author('a1'), mk_author('a2')
        article = mk_article('x', authors=[first])
        Article.objects.filter(pk=article.pk).update(author=second)
        self.assertEqual(names(article), ['a1'])


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sql, self.params = sql, tuple(params or ())

    def fetchone(self):
        if self.sql.lstrip().upper().startswith('SELECT COUNT'):
            return (self.connection.rows,)
        return self.connection.columns.get(self.params)


class FakeIntrospection:
    def __init__(self, connection):
        self.connection = connection

    def table_names(self, cursor=None):
        return list(self.connection.tables)


class FakeConnection:
    """The few things the migration asks of a database connection."""

    alias = 'default'

    def __init__(self, vendor='mysql', columns=None, tables=(), rows=0):
        self.vendor, self.columns, self.tables, self.rows = vendor, columns or {}, tables, rows
        self.introspection = FakeIntrospection(self)

    def cursor(self):
        return FakeCursor(self)


class FakeSchemaEditor:
    sql_create_table = 'CREATE TABLE %(table)s (%(definition)s)'

    def __init__(self, connection):
        self.connection, self.sql, self.created = connection, [], []

    def execute(self, sql, params=()):
        self.sql.append(sql)

    def create_model(self, model):
        self.created.append((model._meta.db_table, self.sql_create_table))


class KeyCollationMigrationTests(Base):
    """MySQL refuses a foreign key between columns with different collations (error 3780). The existing tables were
    created under utf8mb4_0900_ai_ci, but TiDB creates a new table under its own default, utf8mb4_bin; and TiDB refuses
    to change the collation of an indexed column afterwards (error 8200), so the table has to be born right."""

    def module(self):
        from importlib import import_module
        return import_module('app.migrations.0017_articleauthor')

    def run_operation(self, name, connection):
        editor = FakeSchemaEditor(connection)
        getattr(self.module(), name)().database_forwards('app', editor, None, None)
        return editor.sql

    def create_table(self, connection):
        from django.db.migrations.loader import MigrationLoader
        to_state = MigrationLoader(None, ignore_no_migrations=True).project_state(('app', '0017_articleauthor'))
        operation = next(op for op in self.module().Migration.operations
                         if getattr(op, 'name', None) == 'ArticleAuthor')
        editor = FakeSchemaEditor(connection)
        operation.database_forwards('app', editor, None, to_state)
        return editor

    def test_the_table_is_created_in_the_collation_of_the_tables_it_references(self):
        editor = self.create_table(FakeConnection(columns={
            ('app_article',): ('utf8mb4', 'utf8mb4_0900_ai_ci'),
            ('app_author',): ('utf8mb4', 'utf8mb4_0900_ai_ci'),
        }))
        [(table, template)] = editor.created
        self.assertEqual(table, 'app_articleauthor')
        self.assertTrue(template.endswith(') DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci'), template)
        self.assertEqual(editor.sql_create_table, FakeSchemaEditor.sql_create_table, 'the template is put back')

    def test_referenced_tables_in_different_collations_stop_the_migration(self):
        # One table default cannot match two collations; a foreign key would fail anyway, so fail before creating.
        connection = FakeConnection(columns={
            ('app_article',): ('utf8mb4', 'utf8mb4_0900_ai_ci'),
            ('app_author',): ('utf8mb4', 'utf8mb4_unicode_ci'),
        })
        with self.assertRaises(RuntimeError):
            self.create_table(connection)

    def test_other_databases_create_the_table_as_usual(self):
        editor = self.create_table(FakeConnection(vendor='sqlite'))
        self.assertEqual(editor.created, [('app_articleauthor', FakeSchemaEditor.sql_create_table)])
        self.assertEqual(self.run_operation('DropFailedAttempt', FakeConnection(vendor='sqlite', tables=['app_articleauthor'])), [])

    def test_an_empty_table_left_by_the_failed_attempt_is_dropped(self):
        sql = self.run_operation('DropFailedAttempt', FakeConnection(tables=['app_articleauthor'], rows=0))
        self.assertEqual(sql, ['DROP TABLE `app_articleauthor`'])

    def test_a_table_with_rows_is_never_dropped(self):
        connection = FakeConnection(tables=['app_articleauthor'], rows=3)
        with self.assertRaises(RuntimeError):
            self.run_operation('DropFailedAttempt', connection)

    def test_nothing_to_drop_when_the_table_is_not_there(self):
        self.assertEqual(self.run_operation('DropFailedAttempt', FakeConnection(tables=['app_article'])), [])

    def test_no_column_is_altered_after_the_table_is_created(self):
        import inspect
        module = self.module()
        self.assertFalse(hasattr(module, 'MatchKeyCollations'))
        self.assertNotIn('ALTER TABLE', inspect.getsource(module))
        self.assertEqual(type(module.Migration.operations[0]).__name__, 'DropFailedAttempt')
