"""Turn an HTML-only email body into readable plain text using only the standard library."""

import html
import re
from html.parser import HTMLParser

_SKIP = {"style", "script", "head", "title", "template"}
_BREAKS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "blockquote", "hr"}
_VOID = {"br", "hr", "img", "meta", "link", "input"}
_HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(px)?\s*(;|$)", re.IGNORECASE)
_INVISIBLE = re.compile("[\u034f\u200b\u200c\u200d\u2060\ufeff\u00ad\u2007]")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden_stack: list[str] = []
        self._href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {k: v or "" for k, v in attrs}
        if tag not in _VOID and (
            self._hidden_stack or tag in _SKIP or _HIDDEN.search(attributes.get("style", ""))
        ):
            self._hidden_stack.append(tag)
            return
        if self._hidden_stack:
            return
        if tag in _BREAKS:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")
        if tag == "a":
            self._href = attributes.get("href")
            self._link_text = []

    def handle_endtag(self, tag: str) -> None:
        if self._hidden_stack:
            if tag in self._hidden_stack:
                # Unclosed children are dropped together with their hidden parent.
                while self._hidden_stack and self._hidden_stack.pop() != tag:
                    pass
            return
        if tag == "a" and self._href is not None:
            text = "".join(self._link_text).strip()
            # Keep the target of links: meeting and booking URLs often exist only in the href.
            if self._href.startswith(("http://", "https://")) and self._href not in text:
                self.parts.append(f" ({self._href})")
            self._href = None
        if tag in _BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._hidden_stack:
            return
        self.parts.append(data)
        if self._href is not None:
            self._link_text.append(data)


def html_to_text(markup: str) -> str:
    """Convert HTML to text: drops hidden preheaders and styles, keeps link targets and line breaks."""
    if not markup:
        return ""
    parser = _TextExtractor()
    try:
        parser.feed(markup)
        parser.close()
        text = "".join(parser.parts)
    except Exception:  # A malformed email must never block the sync
        text = html.unescape(re.sub(r"<[^>]+>", " ", markup))
    return normalize_text(text)


def normalize_text(text: str) -> str:
    """Remove invisible padding characters and collapse runs of whitespace."""
    text = _INVISIBLE.sub("", text).replace("\xa0", " ").replace("\r", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
