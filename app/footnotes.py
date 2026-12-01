import re
from html import escape
from html.parser import HTMLParser

from django.utils.translation import gettext

from .sanitize import VOID_TAGS

BUTTON = ('<button type="button" class="footnote-ref" aria-label="{label} {n}" aria-controls="fn-{n}" '
          'aria-expanded="false">{n}</button>')
NOTE = ('<aside class="footnote-note" id="fn-{n}" role="note" hidden>'
        '<span class="footnote-number">{n}</span>{text}</aside>')
NOTES = '<div class="footnote-notes">{notes}</div>'
ANCHOR = '<span class="footnote-anchor">{word}{button}</span>'
LAST_WORD = re.compile(r'\S+$')


class FootnoteRenderer(HTMLParser):
    """Works on sanitized HTML only: it is well-formed, so the tags are copied back as they stand. The notes go
    after the top-level block holding their markers, as an <aside> cannot sit inside a paragraph."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []
        self.depth = 0
        self.notes = []
        self.count = 0
        self.in_marker = False
        # A bare number says nothing to a screen reader; the name tells what the button opens.
        self.label = gettext('Примітка')

    def flush_notes(self):
        # One group per block, so the notes of a paragraph stay together and apart from the next paragraph.
        if self.notes:
            self.out.append(NOTES.format(notes=''.join(
                NOTE.format(n=n, text=escape(text, quote=False)) for n, text in self.notes)))
            self.notes.clear()

    def add_marker(self, button):
        """A browser may break a line before an inline button, leaving the marker alone at the start of the next
        line; kept in one unbreakable span with the word it follows (punctuation included), it moves with it.
        Text right before the marker is the last chunk of output; a tag or a space there leaves nothing to bind."""
        last = self.out[-1] if self.out else ''
        word = None if last.startswith('<') else LAST_WORD.search(last)
        if word:
            self.out[-1] = last[:word.start()]
            button = ANCHOR.format(word=word.group(), button=button)
        self.out.append(button)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'sup' and 'footnote' in (attrs.get('class') or '').split():
            self.in_marker = True
            if attrs.get('data-note'):
                self.count += 1
                self.notes.append((self.count, attrs['data-note']))
                self.add_marker(BUTTON.format(n=self.count, label=self.label))
            return
        self.out.append(self.get_starttag_text())
        if tag not in VOID_TAGS:
            self.depth += 1

    def handle_endtag(self, tag):
        if self.in_marker and tag == 'sup':
            self.in_marker = False
            return
        self.out.append(f'</{tag}>')
        self.depth -= 1
        if self.depth == 0:
            self.flush_notes()

    def handle_data(self, data):
        self.out.append(data)

    def handle_entityref(self, name):
        self.out.append(f'&{name};')

    def handle_charref(self, name):
        self.out.append(f'&#{name};')

    def result(self):
        self.close()
        self.flush_notes()
        return ''.join(self.out)


def render_footnotes(html):
    if 'footnote' not in html:
        return html
    parser = FootnoteRenderer()
    parser.feed(html)
    return parser.result()
