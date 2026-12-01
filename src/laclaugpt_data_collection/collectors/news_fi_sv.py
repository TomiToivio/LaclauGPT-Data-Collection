"""Finnish and Swedish mainstream AI news: keywords in, full articles out (#553).

Five publisher feeds, each with its own qualification rule, and a body that must be the article rather
than the feed's excerpt. Three properties drive the design, and each one exists because the naive version
gets it wrong:

* **The keyword rule is per publisher, not per project.** Yle qualifies on title, description *or* any
  category; HS, Iltalehti and Ilta-Sanomat only on title or description. A single "does it mention
  tekoäly" predicate would quietly widen three publishers' scope.
* **A paywall marker is checked before the article is requested.** HS marks subscriber items
  `<category><![CDATA[ Tilaajille ]]></category>`: the marker arrives inside CDATA, with padding
  whitespace, in a case the publisher does not guarantee. Skipping after the fetch would leak a request
  per paywalled item and still leave the decision to a heuristic.
* **The translated text is a derived field, never a second article.** The record keeps the original
  Finnish/Swedish Markdown as its content and carries the English machine translation beside it with its
  backend and status, so a quotation always resolves to what the publisher wrote.

Nothing here downloads media: all five publishers are text-only for now, and `media_references` stays
empty by construction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from typing import Any, Iterable

#: One rule per publisher. `container` is the publisher's own editorial element (the issue names them);
#: `fallback` is used only when the container yields nothing, and is always reported in the metadata.
SOURCE_RULES: dict[str, dict[str, Any]] = {
    "yle_uutiset": {
        "feed_url": "https://yle.fi/rss/uutiset/tuoreimmat",
        "language": "fi",
        "keyword": "tekoäly",
        "match_categories": True,
        "container": "article",
        "paywall_categories": (),
    },
    "svenska_yle": {
        "feed_url": "https://svenska.yle.fi/rss/senaste-nytt",
        "language": "sv",
        "keyword": "artificiell intelligens",
        "match_categories": True,
        "container": "article",
        "paywall_categories": (),
    },
    "helsingin_sanomat": {
        "feed_url": "https://www.hs.fi/rss/tuoreimmat.xml",
        "language": "fi",
        "keyword": "tekoäly",
        "match_categories": False,
        "container": "article",
        "paywall_categories": ("tilaajille",),
    },
    "iltalehti": {
        "feed_url": "https://www.iltalehti.fi/rss/rss.xml",
        "language": "fi",
        "keyword": "tekoäly",
        "match_categories": False,
        "container": "div.article-body",
        "paywall_categories": (),
    },
    "ilta_sanomat": {
        "feed_url": "https://www.is.fi/rss/tuoreimmat.xml",
        "language": "fi",
        "keyword": "tekoäly",
        "match_categories": False,
        "container": "section.article-body",
        "paywall_categories": (),
    },
}

_TAG = re.compile(r"<[^>]+>")
_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)
_SPACE = re.compile(r"\s+")


def normalize_text(value: str) -> str:
    """Decode entities, strip tags and collapse whitespace, so matching sees words not markup.

    Feed descriptions arrive as HTML fragments with entities (`&auml;`), and category values arrive
    inside CDATA with padding. A substring match on the raw bytes would miss `teko&auml;ly` and would
    match a keyword inside an href.
    """
    if not value:
        return ""
    text = str(value)
    # CDATA wrappers survive in hand-written and some aggregator feeds; unwrap before stripping tags
    # so a marker that arrives as `<![CDATA[ Tilaajille ]]>` is still recognised as that marker.
    text = _CDATA.sub(lambda match: match.group(1), text)
    text = unescape(text)
    text = _TAG.sub(" ", text)
    return _SPACE.sub(" ", text).strip()


def folded(value: str) -> str:
    """Case-insensitive, whitespace-normalised form used for every comparison."""
    return normalize_text(value).casefold()


def is_paywalled(rule: dict[str, Any], categories: Iterable[str]) -> bool:
    """True when a category marks the item as subscriber-only, before any article request."""
    markers = {str(marker).casefold() for marker in rule.get("paywall_categories") or ()}
    if not markers:
        return False
    return any(folded(category) in markers for category in categories)


def entry_qualifies(
    rule: dict[str, Any],
    *,
    title: str,
    description: str,
    categories: Iterable[str],
) -> bool:
    """The publisher's own rule: keyword in title/description, plus categories only where declared."""
    keyword = folded(rule["keyword"])
    if not keyword:
        return False
    if keyword in folded(title) or keyword in folded(description):
        return True
    if rule.get("match_categories"):
        return any(keyword in folded(category) for category in categories)
    return False


def entry_categories(entry: Any) -> list[str]:
    """Category values from a feedparser entry, tolerating `term`, `label` and plain strings."""
    found: list[str] = []
    # feedparser exposes RSS <category> values as `.tags` (and as `.categories` only in some shapes);
    # reading just one of the two silently drops the HS paywall marker.
    raw = list(getattr(entry, "categories", None) or []) + list(getattr(entry, "tags", None) or [])
    for category in raw:
        if isinstance(category, str):
            found.append(category)
            continue
        term = ""
        if hasattr(category, "get"):
            term = str(category.get("term") or category.get("label") or "")
        else:
            term = str(getattr(category, "term", "") or "")
        if term:
            found.append(term)
    return found


# ----------------------------------------------------------------------------------------- extraction

_DROP_TAGS = {
    "script",
    "style",
    "noscript",
    "nav",
    "aside",
    "form",
    "iframe",
    "svg",
    "figure",
    "video",
    "audio",
    "picture",
    "source",
    "header",
    "footer",
}
_BLOCK_TAGS = {"h1", "h2", "h3", "h4", "p", "blockquote", "li"}


class _ContainerParser(HTMLParser):
    """Collect the editorial container's text blocks, with no third-party parser.

    The five publishers use exactly three patterns — `article`, `div.article-body`,
    `section.article-body` — so a general HTML tree is not needed and a dependency is not either.
    Nesting is tracked by depth so a `<div>` inside the body does not end the body.
    """

    def __init__(self, tag: str, class_name: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.tag = tag
        self.class_name = class_name
        self.depth = 0
        self.seen = False
        self._block: str | None = None
        self._buffer: list[str] = []
        self.blocks: list[str] = []
        self._skip = 0

    def _matches(self, tag: str, attrs: dict[str, str]) -> bool:
        if tag != self.tag:
            return False
        if not self.class_name:
            return True
        return self.class_name in (attrs.get("class") or "").split()

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {key: (value or "") for key, value in attrs_list}
        if self.depth == 0:
            if self._matches(tag, attrs):
                self.depth = 1
                self.seen = True
            return
        if tag == self.tag:
            self.depth += 1
        if tag in _DROP_TAGS or tag == "time":
            self._skip += 1
            return
        if self._skip:
            return
        if tag in _BLOCK_TAGS and self._block is None:
            self._block = tag
            self._buffer = []
        if tag == "br" and self._block is not None:
            self._buffer.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.depth == 0:
            return
        if tag in _DROP_TAGS or tag == "time":
            self._skip = max(0, self._skip - 1)
        if self._block == tag:
            text = _SPACE.sub(" ", "".join(self._buffer)).strip()
            if text:
                if tag in {"h1", "h2", "h3", "h4"}:
                    self.blocks.append(f"{'#' * int(tag[1])} {text}")
                elif tag == "blockquote":
                    self.blocks.append("> " + text)
                elif tag == "li":
                    self.blocks.append(f"- {text}")
                else:
                    self.blocks.append(text)
            self._block = None
            self._buffer = []
        if tag == self.tag:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        if self.depth and not self._skip and self._block is not None:
            self._buffer.append(data)


def extract_body(html: str, selector: str) -> dict[str, Any]:
    """Extract the editorial body with the publisher's selector — `tag` or `tag.class`.

    Returns Markdown, plain text and how it was obtained. When the selector finds nothing the caller
    gets `status="missing_container"` rather than a silent fallback to the whole page: a publisher
    redesign must be visible in the diagnostics, not become a record full of navigation.
    """
    tag, _, class_name = selector.partition(".")
    parser = _ContainerParser(tag.strip(), class_name.strip())
    try:
        parser.feed(html or "")
        parser.close()
    except Exception as exc:  # noqa: BLE001 - malformed HTML is a reported condition, not a crash
        return {
            "status": "parse_error",
            "selector": selector,
            "detail": type(exc).__name__,
            "markdown": "",
            "text": "",
        }
    if not parser.seen:
        return {"status": "missing_container", "selector": selector, "markdown": "", "text": ""}
    markdown = "\n\n".join(parser.blocks).strip()
    text = _SPACE.sub(" ", re.sub(r"[#>\-]\s", " ", markdown)).strip()
    if not text:
        return {"status": "empty_container", "selector": selector, "markdown": "", "text": ""}
    return {"status": "ok", "selector": selector, "markdown": markdown, "text": text}


# ---------------------------------------------------------------------------------------- translation


def translate_markdown(
    markdown: str,
    *,
    source_language: str,
    target_language: str = "en",
    max_chars: int = 4500,
) -> dict[str, Any]:
    """Translate paragraph by paragraph, preserving structure; report status, never raise.

    Paragraph-level chunks keep the Markdown readable and stay inside the backend's per-request limit.
    A failure is recorded with its reason and the original text is untouched: the record is still
    valid evidence, it simply has no translation yet.
    """
    if not markdown.strip():
        return {"status": "empty", "text": "", "backend": ""}
    try:
        from deep_translator import GoogleTranslator
    except ImportError:
        return {"status": "backend_unavailable", "text": "", "backend": "deep-translator"}

    translator = GoogleTranslator(source=source_language, target=target_language)
    translated: list[str] = []
    for block in markdown.split("\n\n"):
        if not block.strip():
            continue
        if len(block) > max_chars:
            return {
                "status": "too_long",
                "text": "",
                "backend": "deep-translator",
                "detail": f"block of {len(block)} characters exceeds {max_chars}",
            }
        try:
            translated.append(str(translator.translate(block)))
        except Exception as exc:  # noqa: BLE001 - a translation failure must not lose the article
            return {
                "status": "failed",
                "text": "",
                "backend": "deep-translator",
                "detail": type(exc).__name__,
            }
    return {
        "status": "ok",
        "text": "\n\n".join(translated),
        "backend": "deep-translator/google",
        "target": target_language,
    }


@dataclass
class NewsItem:
    """One candidate article, before and after full-text retrieval."""

    source: str
    url: str
    canonical_url: str
    title: str
    language: str
    published: str = ""
    categories: list[str] = field(default_factory=list)
    author: str = ""
    body: dict[str, Any] = field(default_factory=dict)
    translation: dict[str, Any] = field(default_factory=dict)
    retrieval: str = ""

    def to_metadata(self) -> dict[str, Any]:
        """What the record keeps beside the article: provenance, never a second copy of the text."""
        return {
            "news_source": self.source,
            "categories": self.categories,
            "body_selector": self.body.get("selector", ""),
            "body_status": self.body.get("status", ""),
            "retrieval": self.retrieval,
            "translation_status": self.translation.get("status", ""),
            "translation_backend": self.translation.get("backend", ""),
        }


# ------------------------------------------------------------------------------------- record shape


def build_record_data(
    item: "NewsItem",
    *,
    collection_id: str = "ai26",
    arena: str = "media",
    collected_at: str = "",
) -> dict[str, Any]:
    """Map a retrieved article onto the canonical envelope the sink validates.

    The original language Markdown is `content.text`; the English machine translation is
    `content.translated_text`. They are separate fields on purpose: an analysis that quotes a translated
    passage can still resolve the passage back to what the publisher published.
    """
    from datetime import UTC, datetime

    stamp = collected_at or datetime.now(UTC).isoformat()
    metadata = item.to_metadata()
    provenance = [
        {
            "stage": "collection",
            "collector": f"news_fi_sv:{item.source}",
            "method": item.retrieval or "http",
            "visited_url": item.url,
            "captured_at": stamp,
            "metadata": {
                "body_status": metadata["body_status"],
                "body_selector": metadata["body_selector"],
            },
        }
    ]
    if item.translation.get("status") == "ok":
        provenance.append(
            {
                "stage": "translation",
                "collector": "news_fi_sv:translate",
                "method": str(item.translation.get("backend") or ""),
                "captured_at": stamp,
                "metadata": {
                    "source_language": item.language,
                    "target_language": str(item.translation.get("target") or "en"),
                },
            }
        )
    return {
        "collection_id": collection_id,
        "arena": arena,
        "source_url": item.canonical_url,
        "source": {
            "platform": "web",
            "source_type": "WEB",
            "author": item.author or item.source,
            "created_at": item.published or stamp,
            "collected_at": stamp,
            "collector": f"news_fi_sv:{item.source}",
            "collection_method": item.retrieval or "http",
            "language": item.language,
            "raw_metadata": metadata,
        },
        "content": {
            "text": str(item.body.get("markdown") or ""),
            "title": item.title,
            "language": item.language,
            "translated_text": item.translation.get("text") or None,
            "media_references": [],
            "file_references": [],
        },
        "provenance": provenance,
    }
