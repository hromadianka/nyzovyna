# Task 001 — Old `Article.author` field still exists next to the author list

## Finding

Articles got several ordered authors through `ArticleAuthor` (migrations
`0017_articleauthor`, `0018_copy_article_authors`). That was release 1 of a
two-step rollout: the old single-author field `Article.author` was kept on
purpose, so the previous release keeps working while the new one is being
deployed and a rollback does not lose bylines.

Until release 2 the code carries three pieces that exist only for that
transition, and one visible inconsistency:

- `set_authors` writes the first author into the old field on every save.
- `ordered_authors` and the author page fall back to the old field for an
  article that has no links (one saved by the previous release during the
  rollout).
- In the Django admin the old `author` field of an article is still
  editable, but it no longer affects the byline. An edit there silently
  does nothing for readers.

This is not a bug to fix in place: the fallback and the copy are correct
for the transition. The task is to finish the transition once release 1
has been verified in production.

## Where

- `app/models.py:183` (`Article.author`) — the old foreign key, kept with
  `related_name='+'`.
- `app/models.py:231` (`Article.set_authors`) — copies the first author
  into the old field.
- `app/models.py:235` (`Article.ordered_authors`) — falls back to the old
  field when there are no links.
- `app/views.py:286` (`author_detail`) — the `legacy` branch lists articles
  that have the old field only.
- `app/admin.py:7` — `Article` is registered with the default admin, which
  shows the old field.
- `app/migrations/0018_copy_article_authors.py` (`copy_authors`) — the
  idempotent copy to reuse.
- `prod_tests/test_p_article_authors.py:35`
  (`test_the_first_author_is_kept_in_the_old_field_for_a_rollback`) and
  `:205` (`LegacyAuthorFallbackTests`) — tests of the transition behaviour.

## What to do

1. Confirm release 1 is live and healthy: in production `app_articleauthor`
   exists, the last applied migration is `0018_copy_article_authors`, and
   no article is left without links
   (`Article.objects.exclude(author=None).filter(author_links=None)`).
2. Add migration `0019`: first a `RunPython` that calls `copy_authors`
   again (articles saved by the old code during the rollout), then, in a
   separate migration `0020`, `RemoveField('article', 'author')`. Keep data
   and schema apart, as in `0017`/`0018`: MySQL and TiDB cannot roll back a
   failed migration.
3. Remove the copy of the first author from `set_authors`, the fallback
   from `ordered_authors`, and the `legacy` branch from `author_detail`.
4. Remove the two transition tests listed above; keep
   `test_links_win_over_the_old_field` only if it still has a meaning.
5. Rehearse both migrations on a copy of production data before deploying.

## Acceptance criteria

- `Article` has no `author` field; `manage.py makemigrations --check`
  reports no changes.
- On a copy of production data every article that had an author has at
  least one `ArticleAuthor` row after the migrations, and the article
  count is unchanged.
- `git grep -n "author_id\|legacy" -- app/models.py app/views.py` finds
  none of the transition code.
- The article admin page no longer shows a single-author field.
- The full suite (`prod_tests`, `app.security_tests`, `app`) passes.
