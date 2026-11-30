from django.contrib.auth.models import User
from django.db import models
from django.db.models.functions import Substr
import uuid
import logging

from django.conf import settings
from django.core.files.storage import storages
from django.templatetags.static import static
from django.utils.html import strip_tags
from django.utils.timezone import now
from ckeditor.fields import RichTextField
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.db import IntegrityError, transaction
from .slugs import make_slug, unique_slug

MAX_CATEGORY_DEPTH = 5
PLACEHOLDER_IMAGE = 'img/card-example.png'
logger = logging.getLogger(__name__)


def safe_image_url(image):
    """URL of an ImageField file; a missing file or a storage hiccup must not break the whole page."""
    try:
        return image.url if image else static(PLACEHOLDER_IMAGE)
    except Exception:
        logger.exception('image url failed for %r', getattr(image, 'name', image))
        return f'{settings.STATIC_URL}{PLACEHOLDER_IMAGE}'


# Twice the CSS box, so pictures stay sharp on high-density screens. Boxes that CSS fills with background-size: cover
# only get a width limit: cropping here too would cut the picture twice. A fixed set keeps the number of derived
# images Cloudinary has to generate (and bill) small.
IMAGE_PRESETS = {
    'card': 'c_limit,w_1000',
    'hero': 'c_limit,w_1600',
    'avatar': 'c_fill,g_auto,w_100,h_100',
    'portrait': 'c_fill,g_auto,w_240,h_240',
    'book': 'c_fill,g_auto,w_600,h_900',
    'thumb': 'c_fill,g_auto,w_320,h_200',
    'book_thumb': 'c_fill,g_auto,w_180,h_270',
}
CLOUDINARY_IMAGE_UPLOAD = '/image/upload/'


def sized_image_url(image, preset):
    """A list page must not download full-size originals. Cloudinary resizes on request when the transformation sits
    between upload/ and the version; q_auto and f_auto go last, as its docs advise. Other URLs cannot be resized."""
    transformation = IMAGE_PRESETS[preset]
    url = safe_image_url(image)
    if '//res.cloudinary.com/' not in url or CLOUDINARY_IMAGE_UPLOAD not in url:
        return url
    return url.replace(CLOUDINARY_IMAGE_UPLOAD, f'{CLOUDINARY_IMAGE_UPLOAD}{transformation}/q_auto/f_auto/', 1)



def save_with_unique_slug(instance, build_base, max_length, save, attempts=5):
    """Two writers can pick the same free slug; the unique index rejects the loser, which simply retries."""
    for attempt in range(attempts):
        base = build_base()
        if attempt < 2:
            instance.slug = unique_slug(type(instance), base, max_length, pk=instance.pk)
        else:
            tag = f'-{uuid.uuid4().hex[:8]}'
            instance.slug = f'{base[:max_length - len(tag)].rstrip("-")}{tag}'
        try:
            with transaction.atomic():
                return save()
        except IntegrityError:
            if attempt == attempts - 1:
                raise


def category_ancestors(category):
    """Parents from nearest to root, stopping if the chain loops back on itself."""
    chain, seen = [], {category.pk}
    parent = category.parent
    while parent is not None and parent.pk not in seen:
        chain.append(parent)
        seen.add(parent.pk)
        parent = parent.parent
    return chain

# Create your models here.


class Editor(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)

    def __str__(self):
        return self.user.username

class Author(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    image = models.ImageField(upload_to='images/', default='card-example.png')
    name_en = models.CharField(max_length=100)
    slug = models.SlugField(max_length=100, unique=True, blank=True, null=True)
    #slug = models.SlugField(max_length=200, blank=True, null=True)
    description_en = models.TextField()
    name_ua = models.CharField(max_length=100)
    description_ua = models.TextField()

    def save(self, *args, **kwargs):
        if self.slug:
            return super().save(*args, **kwargs)
        save_with_unique_slug(self, lambda: make_slug(self.name_en or self.name_ua, 'author'), 100,
                              lambda: super(Author, self).save(*args, **kwargs))

    @property
    def image_url(self):
        return safe_image_url(self.image)

    def get_absolute_url(self):
        return reverse('author_detail', args=[self.slug])

    def __str__(self):
        return self.name_en

class Category(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    name_ua = models.CharField(max_length=100)
    name_en = models.CharField(max_length=100)
    #slug = models.SlugField(max_length=200, blank=True, null=True)
    slug = models.SlugField(max_length=100, unique=True, blank=True, null=True)
    parent = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='children')
    order = models.IntegerField(default=0)

    def save(self, *args, **kwargs):
        if self.slug:
            return super().save(*args, **kwargs)
        save_with_unique_slug(self, lambda: make_slug(self.name_ua or self.name_en, 'category'), 100,
                              lambda: super(Category, self).save(*args, **kwargs))

    def get_absolute_url(self):
        return reverse('category_articles', args=[self.slug])

    def __str__(self):
        return self.name_ua

    def clean(self):
        if not self.parent_id:
            return
        if self.parent_id == self.pk:
            raise ValidationError('A category cannot be its own ancestor.')
        depth, seen, parent = 0, set(), self.parent
        while parent is not None and parent.pk not in seen:
            if parent.pk == self.pk:
                raise ValidationError('A category cannot be its own ancestor.')
            seen.add(parent.pk)
            depth += 1
            parent = parent.parent
        if depth > MAX_CATEGORY_DEPTH:
            raise ValidationError(f'Categories can be nested at most {MAX_CATEGORY_DEPTH} levels deep.')

    class Meta:
        ordering = ['order']

EXCERPT_CHARS = 1000  # more than any template shows: cards cut the text at 160 or 700 characters


class ArticleQuerySet(models.QuerySet):
    def public(self):
        return self.filter(is_published=True, publish_at__lte=now())

    def card(self):
        """For lists of cards: skip the full text and its search copy, fetch only the start of the plain text.

        Every list page used to pull whole articles (about 2 MB for the home page) to show a 160-700 character
        excerpt. Use Article.excerpt in the template; it falls back to the full text for objects loaded another way.
        """
        return self.defer('text', 'search_text').annotate(excerpt_src=Substr('search_text', 1, EXCERPT_CHARS))

    def with_authors(self):
        """One extra query for the byline however many authors an article has."""
        links = ArticleAuthor.objects.select_related('author').order_by('order')
        return self.prefetch_related(models.Prefetch('author_links', queryset=links))


class Article(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    # Superseded by `authors`; still written with the first author so a rollback to the previous release keeps bylines.
    author = models.ForeignKey(Author, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    authors = models.ManyToManyField(Author, through='ArticleAuthor', related_name='articles')
    name = models.TextField()
    #slug = models.SlugField(max_length=200, blank=True, null=True)
    slug = models.SlugField(max_length=200, unique=True, blank=True, null=True)
    text = RichTextField()
    search_text = models.TextField(blank=True, default='', editable=False)
    image = models.ImageField(upload_to='images/', default='card-example.png')
    categories = models.ManyToManyField(Category, related_name='categories')
    language = models.CharField(max_length=2, choices=(('ua', 'Українська'), ('en', 'Англійська')), default='ua')
    created_at = models.DateTimeField(auto_now_add=True)
    views = models.IntegerField(default=0)
    reactions = models.IntegerField(default=0)
    publish_at = models.DateTimeField(default=now, help_text="Час, коли стаття стане доступною")
    is_published = models.BooleanField(default=False)

    objects = ArticleQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=['language', 'is_published', '-publish_at'], name='art_lang_pub_date'),
            models.Index(fields=['language', 'is_published', '-views'], name='art_lang_pub_views'),
            models.Index(fields=['is_published', '-views'], name='art_pub_views'),
        ]

    def save(self, *args, **kwargs):
        self.search_text = strip_tags(self.text or '')
        if kwargs.get('update_fields') is not None and 'text' in kwargs['update_fields']:
            kwargs['update_fields'] = {*kwargs['update_fields'], 'search_text'}
        source = self.slug or self.name
        previous = None if self._state.adding else Article.objects.filter(pk=self.pk).values_list('slug', flat=True).first()
        save_with_unique_slug(self, lambda: make_slug(source, 'article'), 200,
                              lambda: super(Article, self).save(*args, **kwargs))
        ArticleSlugHistory.objects.filter(slug=self.slug).delete()
        if previous and previous != self.slug:
            ArticleSlugHistory.objects.update_or_create(slug=previous, defaults={'article': self})

    @property
    def image_url(self):
        return safe_image_url(self.image)

    def set_authors(self, authors):
        """The byline order is the editor's, so links are rewritten in the given order rather than diffed."""
        with transaction.atomic():
            ArticleAuthor.objects.filter(article=self).delete()
            ArticleAuthor.objects.bulk_create(
                ArticleAuthor(article=self, author=author, order=position) for position, author in enumerate(authors))
            first = authors[0] if authors else None
            Article.objects.filter(pk=self.pk).update(author=first)
            self.author = first

    @property
    def ordered_authors(self):
        authors = [link.author for link in self.author_links.all()]
        # An article saved by the previous release during the rollout has the old field only.
        if not authors and self.author_id:
            return [self.author]
        return authors

    @property
    def excerpt(self):
        """Text for a card: the short plain-text start when loaded with card(), otherwise the full text."""
        source = self.__dict__.get('excerpt_src')
        return source or self.text  # empty only for an article without text, or one saved without search_text

    def get_absolute_url(self):
        return reverse('article', args=[self.slug])

    def __str__(self):
        return self.name

class ArticleAuthor(models.Model):
    """An author of an article; `order` is the byline position the editor chose, 0 first."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='author_links')
    author = models.ForeignKey(Author, on_delete=models.CASCADE, related_name='article_links')
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order']
        constraints = [models.UniqueConstraint(fields=['article', 'author'], name='art_author_unique')]
        indexes = [models.Index(fields=['article', 'order'], name='art_author_order')]


class ArticleSlugHistory(models.Model):
    """Former slugs of an article, so links to the old URL keep working after the slug is edited."""
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='old_slugs')
    slug = models.SlugField(max_length=200, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Comment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    author = models.CharField(max_length=100)
    text = models.TextField(default='')
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name='comments')
    created_at = models.DateTimeField(auto_now_add=True)
    parent_comment = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='replies')

    def clean(self):
        if self.parent_comment_id:
            if self.parent_comment_id == self.pk:
                raise ValidationError('A comment cannot reply to itself.')
            if self.parent_comment.article_id != self.article_id:
                raise ValidationError('A reply must belong to the same article as its parent.')

class AboutUsText(models.Model):
    text_ua = models.TextField(default='')
    text_en = models.TextField(default='')

def book_storage():
    """Django calls this when the model classes load; tests and local runs point the 'books' alias at the file system."""
    return storages['books']


def book_file_path(instance, filename):
    return f'books/{instance.book.slug}-{uuid.uuid4().hex[:8]}.pdf'


class Book(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    title = models.CharField(max_length=300)
    slug = models.SlugField(max_length=200, unique=True, blank=True, null=True)
    book_author = models.CharField(max_length=200, blank=True)
    summary = models.TextField(max_length=400)
    annotation = RichTextField()
    # No default file, unlike articles: a name that points to nothing in the storage gives a broken image.
    cover = models.ImageField(upload_to='covers/', blank=True)
    language = models.CharField(max_length=2, choices=(('ua', 'Українська'), ('en', 'Англійська')), default='ua')
    is_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    # The sitemap's lastmod: crawlers revisit a book only when this changes, not on its creation date.
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.slug:
            return super().save(*args, **kwargs)
        save_with_unique_slug(self, lambda: make_slug(self.title, 'book'), 200,
                              lambda: super(Book, self).save(*args, **kwargs))

    @property
    def cover_url(self):
        return safe_image_url(self.cover)

    def get_absolute_url(self):
        return reverse('book', args=[self.slug])

    def __str__(self):
        return self.title


class BookFile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name='files')
    # 255, not Django's default 100: Cloudinary cuts the name to max_length and a raw file needs its extension
    file = models.FileField(upload_to=book_file_path, storage=book_storage, max_length=255)
    label = models.CharField(max_length=100)
    # Stored at upload: asking Cloudinary for the size of every file would be a network call per page view.
    size = models.PositiveIntegerField(default=0, editable=False)
    downloads = models.PositiveIntegerField(default=0, editable=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order', 'pk']

    def save(self, *args, **kwargs):
        if self._state.adding and self.file:
            self.size = self.file.size
        super().save(*args, **kwargs)

    def __str__(self):
        return self.label
