from django.db import migrations


def copy_authors(apps, schema_editor):
    """Every article had exactly one author; it becomes the first of its byline. Skips articles that already have
    links, so a second run (or the cleanup release) does not duplicate them."""
    Article = apps.get_model('app', 'Article')
    ArticleAuthor = apps.get_model('app', 'ArticleAuthor')
    linked = set(ArticleAuthor.objects.values_list('article_id', flat=True))
    ArticleAuthor.objects.bulk_create(
        ArticleAuthor(article_id=article_id, author_id=author_id, order=0)
        for article_id, author_id in Article.objects.exclude(author=None).values_list('id', 'author_id')
        if article_id not in linked)


class Migration(migrations.Migration):
    """Kept apart from 0017: MySQL cannot roll back a failed migration, and this copy can simply be run again."""

    dependencies = [
        ('app', '0017_articleauthor'),
    ]

    operations = [
        migrations.RunPython(copy_authors, migrations.RunPython.noop),
    ]
