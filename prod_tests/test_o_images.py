import re

from django.templatetags.static import static
from django.test import SimpleTestCase, override_settings

from app.models import PLACEHOLDER_IMAGE, Article, Book
from app.templatetags.app_tags import sized

from .helpers import TEMPLATES_DIR, Base, mk_article

CLOUDINARY = {
    'default': {'BACKEND': 'cloudinary_storage.storage.MediaCloudinaryStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}
ORIGINAL = 'https://res.cloudinary.com/x/image/upload/v1/media/images/pic'


@override_settings(STORAGES=CLOUDINARY)
class CloudinaryPresetTests(SimpleTestCase):
    """A card must not download a 600 KB banner: Cloudinary resizes the file when the URL asks for it."""

    def test_the_original_url_is_what_the_storage_gives(self):
        self.assertEqual(Article(image='media/images/pic').image.url, ORIGINAL)

    def test_the_preset_goes_between_upload_and_the_version(self):
        self.assertEqual(sized(Article(image='media/images/pic').image, 'card'),
                         'https://res.cloudinary.com/x/image/upload/c_limit,w_1000/q_auto/f_auto/v1/media/images/pic')

    def test_every_preset_resizes(self):
        for preset in ('card', 'hero', 'avatar', 'portrait', 'book', 'thumb', 'book_thumb'):
            with self.subTest(preset=preset):
                url = sized(Article(image='media/images/pic').image, preset)
                self.assertRegex(url, r'/image/upload/c_(fill|limit),[^/]*w_\d+[^/]*/q_auto/f_auto/v1/media/images/pic$')

    def test_an_unknown_preset_is_an_error(self):
        with self.assertRaises(KeyError):
            sized(Article(image='media/images/pic').image, 'huge')


class NonCloudinaryImageTests(SimpleTestCase):
    def test_a_file_outside_cloudinary_keeps_its_url(self):
        image = Article(image='images/pic.png').image
        self.assertEqual(sized(image, 'card'), image.url)

    def test_a_missing_image_gives_the_placeholder(self):
        self.assertEqual(sized(Book(cover='').cover, 'book'), static(PLACEHOLDER_IMAGE))


class TemplatesUsePresetsTests(SimpleTestCase):
    def test_no_template_shows_an_image_at_its_original_size(self):
        found = [f'{path.name}: {match}' for path in sorted(TEMPLATES_DIR.rglob('*.html'))
                 for match in re.findall(r'\.(?:image_url|cover_url)\b', path.read_text(encoding='utf-8'))]
        self.assertEqual(found, [])


@override_settings(STORAGES=CLOUDINARY)
class BookListImageTests(Base):
    def test_book_list_covers_are_not_cropped_before_css_crops_them(self):
        Book.objects.create(title='B', summary='s', annotation='a', cover='media/covers/c', is_published=True)
        html = self.client.get('/books').content.decode()
        self.assertRegex(html, r'/image/upload/c_limit,w_\d+/q_auto/f_auto/v1/media/covers/c')
        self.assertNotIn('c_fill', html)


@override_settings(STORAGES=CLOUDINARY)
class HomePageImageTests(Base):
    def test_home_page_cards_use_the_card_preset(self):
        mk_article('a-1', image='media/images/pic')
        html = self.client.get('/').content.decode()
        self.assertRegex(html, r'/image/upload/c_limit,w_\d+/q_auto/f_auto/v1/media/images/pic')
        self.assertNotIn(ORIGINAL, html)
