"""KAP disclosure body HTML → plain Turkish text for scoring (parser version KAP_HTML_v1)."""

import re

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString

from app.services.text_hygiene import normalise_text

PARSER_VERSION = "KAP_HTML_v1"

_HIDDEN_STYLE = re.compile(r"display\s*:\s*none", re.IGNORECASE)
_DROP_CLASSES = frozenset(
    {"content-en", "display-none", "taxonomy-field-name", "taxonomy-field-documentation"}
)
# form labels, section headers and column headers: structure, not language
_LABEL_CLASSES = frozenset(
    {
        "taxonomy-field-title",
        "taxonomy-abstract-title",
        "taxonomy-dimensional-header-cell",
        "info-table-title-cell",
        "report-lang-header",
        "txtWhite",  # older GWT form template: section header bar
    }
)
_LEGACY_LABEL = frozenset({"bold", "font14"})
_VALUE_CLASSES = frozenset(
    {
        "text-block-value",
        "control-label",
        "taxonomy-context-value",
        "taxonomy-context-value-summernote",
    }
)
_BLOCK_TAGS = (
    "p", "div", "br", "tr", "td", "th", "li", "ul", "ol", "table", "tbody",
    "h1", "h2", "h3", "h4", "h5", "h6",
)  # fmt: skip
_FREE_TEXT = "\x00"
_MIN_FORM_WORDS = 5
_WORD = re.compile(r"[^\W\d_]{2,}")  # a run of 2+ letters


def visible_soup(html: str, *, drop_labels: bool = False) -> BeautifulSoup:
    """Parse KAP body HTML and remove English, hidden and internal-only elements."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(True):
        if not isinstance(tag, Tag) or tag.decomposed:
            continue
        classes = set(tag.get("class") or [])
        style = str(tag.get("style") or "")
        if classes & _DROP_CLASSES or _HIDDEN_STYLE.search(style):
            tag.decompose()  # English, hidden or internal: drop the whole subtree
            continue
        is_label = drop_labels and bool(classes & _LABEL_CLASSES or classes >= _LEGACY_LABEL)
        if is_label and not _contains_value(tag):
            tag.decompose()
    return soup


def _contains_value(tag: Tag) -> bool:
    """A label class on a wrapper must not take the values inside it down with it."""
    return any(
        isinstance(child, Tag) and set(child.get("class") or []) & _VALUE_CLASSES
        for child in tag.find_all(True)
    )


def _block_text(node: Tag) -> str:
    """Text with line breaks only between block elements, so <b>/<span> stay inline."""
    for block in node.find_all(_BLOCK_TAGS):
        if block.name == "br":
            block.replace_with(NavigableString("\n"))
        else:
            block.insert_before(NavigableString("\n"))
            block.insert_after(NavigableString("\n"))
    return node.get_text("")


def parse_kap_body(bodies: list[str]) -> str:
    kept: list[str] = []
    for html in bodies:
        soup = visible_soup(html, drop_labels=True)
        for block in soup.select(".text-block-value"):
            lines = [line for line in _lines(_block_text(block)) if line]
            block.replace_with(
                NavigableString("\n" + "\n".join(_FREE_TEXT + x for x in lines) + "\n")
            )
        for line in _lines(_block_text(soup)):
            if line.startswith(_FREE_TEXT):
                text = line.removeprefix(_FREE_TEXT)
                if text:
                    kept.append(text)
            elif _is_sentence_like(line):
                kept.append(line)
    deduped = [line for i, line in enumerate(kept) if i == 0 or line != kept[i - 1]]
    return normalise_text("\n".join(deduped))


def _lines(text: str) -> list[str]:
    return [normalise_text(line) for line in text.split("\n")]


def _is_sentence_like(line: str) -> bool:
    if not line or line.endswith("?"):
        return False
    return len(_WORD.findall(line)) >= _MIN_FORM_WORDS
