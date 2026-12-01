"""Finnish/Swedish mainstream AI-news collection with full text and translation (#553).

The generic RSS collector stores a feed excerpt. This profile is deliberately
different: it filters each feed by its language-specific AI term (or, for Yle,
its categories), fetches the article body, converts the editorial HTML to
Markdown, and attaches a machine translation to the same canonical record.

The profile is opt-in through a `[[feed]]` row:

    profile = "finnish_news"
    language = "fi"
    keyword = "tekoäly"
    match_categories = true
    body_selector = "article"
    translation_target = "en"

No publisher-specific selectors are guessed: every profile row names them. A
failed article fetch or body extraction is a warning and a retry on the next
poll, never an RSS excerpt passed off as full text.
"""
from __future__ import annotations

import hashlib
import html
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..models import (
    CanonicalRecord,
    CollectionProvenance,
    ContentSection,
    IntermediateSection,
    RawCaptureSection,
    SourceSection,
    canonicalize_source_url,
)
from .base import CollectionResult

TRANSLATION_BACKEND = "deep-translator/google"
DEFAULT_TRANSLATION_TARGET = "en"
MIN_BODY_CHARS = 200
DEFAULT_MAX_CHUNK = 4500


@dataclass(frozen=True, slots=True)
class FinnishNewsFeed:
    """One publisher row from the source manifest."""

    name: str
    feed_url: str
    language: str
    keyword: str
    match_categories: bool = False
    paywall_category: str = ""
    body_selector: str = "article"
    translation_target: str = DEFAULT_TRANSLATION_TARGET
    fetch_profile: str = "http"
    browser_fallback: bool = True
    max_items: int = 20

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "FinnishNewsFeed":
        name = str(row.get("name") or "").strip()
        feed_url = str(row.get("feed_url") or "").strip()
        language = str(row.get("language") or "").strip().lower()
        keyword = str(row.get("keyword") or "").strip()
        if not (name and feed_url and language and keyword):
            raise ValueError("finnish_news feed requires name, feed_url, language and keyword")
        return cls(
            name=name,
            feed_url=feed_url,
            language=language,
            keyword=keyword,
            match_categories=bool(row.get("match_categories", False)),
            paywall_category=str(row.get("paywall_category") or "").strip(),
            body_selector=str(row.get("body_selector") or "article").strip(),
            translation_target=str(row.get("translation_target") or DEFAULT_TRANSLATION_TARGET).strip(),
            fetch_profile=str(row.get("fetch_profile") or "http").strip().lower(),
            browser_fallback=bool(row.get("browser_fallback", True)),
            max_items=max(1, int(row.get("max_items") or 20)),
        )


def _entry_value(entry: Any, key: str, default: Any = "") -> Any:
    if isinstance(entry, Mapping):
        return entry.get(key, default)
    return getattr(entry, key, default)


def _entry_categories(entry: Any) -> list[str]:
    tags = _entry_value(entry, "tags", []) or []
    if isinstance(tags, Mapping):
        tags = [tags]
    categories: list[str] = []
    for tag in tags if isinstance(tags, Iterable) else []:
        if isinstance(tag, Mapping):
            value = tag.get("term") or tag.get("label") or tag.get("scheme") or ""
        else:
            value = getattr(tag, "term", "") or getattr(tag, "label", "")
        value = str(value or "").strip()
        if value:
            categories.append(value)
    # Some small feeds expose a plain <category> without feedparser's tags map.
    raw = _entry_value(entry, "category", "")
    if isinstance(raw, str) and raw.strip():
        categories.append(raw.strip())
    return categories


def _visible(value: str) -> str:
    """Strip tags and decode entities for matching, not for storage."""
    text = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(html.unescape(text).split())


def _article_url(value: str) -> str:
    """Canonical identity plus removal of Yle's feed-origin query parameter."""
    canonical = canonicalize_source_url(value)
    parts = urlsplit(canonical)
    if parts.scheme not in {"http", "https"}:
        return canonical
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() != "origin"
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), ""))


_AUTHOR_PATTERNS = (
    re.compile(r'<meta[^>]+name=["\']author["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+property=["\']article:author["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'"author"\s*:\s*\{[^}]*"name"\s*:\s*"([^"]+)"', re.I),
    re.compile(r'"author"\s*:\s*\[\s*\{[^}]*"name"\s*:\s*"([^"]+)"', re.I),
)


def _extract_author(html_text: str) -> str:
    """Byline from the first explicit metadata/JSON-LD author field, if any."""
    for pattern in _AUTHOR_PATTERNS:
        match = pattern.search(html_text or "")
        if match:
            return _visible(match.group(1))[:200]
    return ""


def _matches(feed: FinnishNewsFeed, entry: Any) -> bool:
    title = _visible(str(_entry_value(entry, "title", "")))
    description = _visible(str(_entry_value(entry, "summary", "") or _entry_value(entry, "description", "")))
    categories = [_visible(category) for category in _entry_categories(entry)]
    haystack = " ".join((title, description)).casefold()
    keyword = feed.keyword.casefold()
    if keyword in haystack:
        return True
    return feed.match_categories and any(keyword in category.casefold() for category in categories)


def _paywalled(feed: FinnishNewsFeed, entry: Any, html_text: str) -> bool:
    if feed.paywall_category:
        marker = feed.paywall_category.casefold()
        if any(_visible(category).casefold() == marker for category in _entry_categories(entry)):
            return True
    lowered = (html_text or "").casefold()
    return any(
        marker in lowered
        for marker in (
            'article:content_tier" content="locked',
            '"isaccessibleforfree": false',
            'data-paywall',
            'class="paywall',
        )
    )


class _TargetCapture(HTMLParser):
    """Capture the first element matching a tag and optional class."""

    def __init__(self, tag: str, class_name: str = "") -> None:
        super().__init__(convert_charrefs=False)
        self.tag = tag.lower()
        self.class_name = class_name
        self.depth = 0
        self.found = False
        self.parts: list[str] = []
        self._capturing = False

    def _is_target(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        class_value = ""
        for key, value in attrs:
            if key.lower() == "class":
                class_value = value or ""
                break
        return tag.lower() == self.tag and (not self.class_name or self.class_name in class_value.split())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._capturing and not self.found and self._is_target(tag, attrs):
            self._capturing = True
            self.found = True
            self.depth = 1
            return
        if self._capturing:
            if tag.lower() == self.tag:
                self.depth += 1
            self.parts.append(self.get_starttag_text() or f"<{tag}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._capturing:
            self.parts.append(self.get_starttag_text() or f"<{tag}/>")

    def handle_endtag(self, tag: str) -> None:
        if not self._capturing:
            return
        if tag.lower() == self.tag:
            self.depth -= 1
            if self.depth == 0:
                self._capturing = False
                return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self._capturing:
            self.parts.append(data)

    def handle_entityref(self, name: str) -> None:
        if self._capturing:
            self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._capturing:
            self.parts.append(f"&#{name};")


class _MarkdownParser(HTMLParser):
    """Small editorial-HTML to Markdown converter; no network or optional deps."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.links: list[str] = []
        self._link_text: list[str] = []
        self._format: list[str] = []

    def _newline(self, count: int = 2) -> None:
        if self.parts:
            self.parts.append("\n" * count)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._newline(2)
            self.parts.append("#" * int(tag[1]) + " ")
        elif tag == "p":
            self._newline(2)
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self._newline()
            self.parts.append("- ")
        elif tag == "blockquote":
            self._newline(2)
            self.parts.append("> ")
        elif tag == "a":
            self.links.append("")
            for key, value in attrs:
                if key.lower() == "href":
                    self.links[-1] = value or ""
            self._link_text.append("")
        elif tag in {"strong", "b"}:
            self._format.append("**")
            self.parts.append("**")
        elif tag in {"em", "i"}:
            self._format.append("*")
            self.parts.append("*")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "svg"}:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "a" and self.links:
            href = self.links.pop()
            label = "".join(self._link_text.pop()).strip()
            if href and label:
                self.parts.append(f"[{label}]({href})")
            elif label:
                self.parts.append(label)
        elif tag in {"strong", "b", "em", "i"} and self._format:
            self.parts.append(self._format.pop())
        elif tag in {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote"}:
            self._newline(2)

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        text = " ".join(data.split())
        if not text:
            return
        if self._link_text:
            self._link_text[-1] += f" {text}"
        else:
            self.parts.append(text + " ")

    def markdown(self) -> str:
        text = "".join(self.parts)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def html_to_markdown(value: str) -> str:
    parser = _MarkdownParser()
    parser.feed(value or "")
    return parser.markdown()


def extract_body(html_text: str, selector: str) -> str:
    tag, _, class_name = selector.partition(".")
    capture = _TargetCapture(tag.strip() or "article", class_name.strip())
    capture.feed(html_text or "")
    return html_to_markdown("".join(capture.parts)) if capture.found else ""


def _chunk(text: str, limit: int = DEFAULT_MAX_CHUNK) -> list[str]:
    """Split on paragraph boundaries, then sentences, preserving order."""
    chunks: list[str] = []
    current = ""
    for paragraph in re.split(r"(\n\s*\n)", text):
        if len(current) + len(paragraph) <= limit:
            current += paragraph
            continue
        if current.strip():
            chunks.append(current)
        current = ""
        while len(paragraph) > limit:
            cut = max(paragraph.rfind(". ", 0, limit), paragraph.rfind("! ", 0, limit),
                      paragraph.rfind("? ", 0, limit), paragraph.rfind("\n", 0, limit))
            cut = cut + 1 if cut > 0 else limit
            chunks.append(paragraph[:cut])
            paragraph = paragraph[cut:]
        current = paragraph
    if current.strip():
        chunks.append(current)
    return chunks or [text]


def translate_text(
    text: str,
    *,
    source: str,
    target: str = DEFAULT_TRANSLATION_TARGET,
    translator: Callable[[str, str, str], str] | None = None,
    attempts: int = 2,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, str, str]:
    """Translate bounded chunks; return ``(text, status, detail)``.

    The caller persists the original even when this returns ``failed`` or
    ``unavailable``. A translation is never allowed to replace source evidence.
    """
    if not text.strip():
        return "", "empty", "no text"
    if target == source:
        return text, "not_needed", "source equals target"
    if translator is None:
        try:
            from deep_translator import GoogleTranslator
        except ImportError:
            return "", "unavailable", "install the finnish-news extra for deep-translator"

        def translator(value: str, src: str, dst: str) -> str:
            return GoogleTranslator(source=src, target=dst).translate(value)

    rendered: list[str] = []
    for chunk in _chunk(text):
        last_error = ""
        for attempt in range(max(1, attempts)):
            try:
                translated = translator(chunk, source, target)
            except Exception as exc:  # noqa: BLE001 - external service boundary
                last_error = f"{type(exc).__name__}: {str(exc)[:160]}"
                if attempt + 1 < attempts:
                    sleep(min(2 ** attempt, 4))
                continue
            if translated and translated.strip():
                rendered.append(translated.strip())
                break
            last_error = "empty translation"
        else:
            return "", "failed", last_error or "translation failed"
    return "\n\n".join(rendered), "translated", ""


def _default_fetch(
    url: str,
    *,
    profile: str,
    browser_fallback: bool,
) -> tuple[str, str, str] | None:
    from ..web_fetch import fetch_html_page, fetch_html_page_with_transport

    if profile == "browser":
        page = fetch_html_page(url, fetch_profile="browser")
        return (page[0], page[1], "firefox") if page else None
    page = fetch_html_page_with_transport(url)
    if page:
        return page
    if browser_fallback:
        page = fetch_html_page(url, fetch_profile="browser")
        if page:
            return page[0], page[1], "firefox"
    return None


class FinnishNewsCollector:
    """Collect one filtered publisher feed, with full text and translation."""

    def __init__(
        self,
        feed: FinnishNewsFeed,
        *,
        parse_feed: Callable[[str], Any] | None = None,
        fetch_article: Callable[..., tuple[str, str, str] | None] | None = None,
        translator: Callable[[str, str, str], str] | None = None,
        now: Callable[[], str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        seen_urls: set[str] | None = None,
    ) -> None:
        self.feed = feed
        self._parse_feed = parse_feed or _parse_feed
        self._fetch_article = fetch_article or _default_fetch
        self._translator = translator
        self._now = now or (lambda: datetime.now(UTC).isoformat())
        self._sleep = sleep
        self._seen = seen_urls if seen_urls is not None else set()

    def collect(self) -> CollectionResult:
        result = CollectionResult()
        result.requests_seen += 1
        try:
            parsed = self._parse_feed(self.feed.feed_url)
        except Exception as exc:  # noqa: BLE001 - feed transport is an external boundary
            result.warnings.append(f"{self.feed.name}: feed transport failure ({type(exc).__name__})")
            return result
        status = getattr(parsed, "status", None)
        if isinstance(status, int) and status >= 400:
            result.warnings.append(f"{self.feed.name}: feed HTTP failure ({status})")
            return result
        entries = list(getattr(parsed, "entries", []) or [])[: self.feed.max_items]
        result.bodies_seen += 1
        result.raw_items_seen += len(entries)

        for entry in entries:
            link = str(_entry_value(entry, "link", "") or "").strip()
            canonical = _article_url(link)
            if not canonical or canonical in self._seen:
                continue
            if not _matches(self.feed, entry):
                continue
            if self.feed.paywall_category and _paywalled(self.feed, entry, ""):
                result.warnings.append(f"{self.feed.name}: paywalled item skipped before fetch")
                continue
            fetched = self._fetch_article(
                canonical,
                profile=self.feed.fetch_profile,
                browser_fallback=self.feed.browser_fallback,
            )
            if not fetched:
                result.warnings.append(f"{self.feed.name}: article fetch failed for {canonical}")
                continue
            final_url, article_html, transport = fetched
            if _paywalled(self.feed, entry, article_html):
                result.warnings.append(f"{self.feed.name}: paywalled article skipped")
                continue
            body = extract_body(article_html, self.feed.body_selector)
            if len(body.strip()) < MIN_BODY_CHARS:
                result.warnings.append(
                    f"{self.feed.name}: article body missing/empty or too short for {canonical}"
                )
                continue
            self._seen.add(canonical)
            record = self._record(
                entry,
                canonical=_article_url(final_url or canonical),
                body=body,
                transport=transport,
                author=_extract_author(article_html),
            )
            if record is not None:
                result.records.append(record)
        if not result.records and not result.warnings:
            result.warnings.append(result.empty_feed_warning(self.feed.name))
        return result

    def _record(
        self,
        entry: Any,
        *,
        canonical: str,
        body: str,
        transport: str,
        author: str = "",
    ) -> CanonicalRecord | None:
        title = _visible(str(_entry_value(entry, "title", "")))
        categories = _entry_categories(entry)
        published = str(
            _entry_value(entry, "published", "") or _entry_value(entry, "updated", "") or ""
        )
        author = author or str(_entry_value(entry, "author", "") or "")
        raw_entry = dict(entry) if hasattr(entry, "items") else {"value": str(entry)}
        document_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        translated_title, title_status, title_detail = translate_text(
            title,
            source=self.feed.language,
            target=self.feed.translation_target,
            translator=self._translator,
            sleep=self._sleep,
        )
        translated_body, body_status, body_detail = translate_text(
            body,
            source=self.feed.language,
            target=self.feed.translation_target,
            translator=self._translator,
            sleep=self._sleep,
        )
        translation_status = "translated" if body_status == "translated" else body_status
        translations = [
            {
                "field": "title",
                "source_language": self.feed.language,
                "target_language": self.feed.translation_target,
                "backend": TRANSLATION_BACKEND,
                "status": title_status,
                "text": translated_title,
                "detail": title_detail,
            },
            {
                "field": "text",
                "source_language": self.feed.language,
                "target_language": self.feed.translation_target,
                "backend": TRANSLATION_BACKEND,
                "status": body_status,
                "text": translated_body,
                "detail": body_detail,
            },
        ]
        metadata = {
            "feed_url": self.feed.feed_url,
            "categories": categories,
            "keyword": self.feed.keyword,
            "body_selector": self.feed.body_selector,
            "retrieval_transport": transport,
            "text_completeness": "full_text",
            "text_source": "article-http" if transport != "firefox" else "article-browser",
            "text_chars": len(body),
            "translation_backend": TRANSLATION_BACKEND,
            "translation_status": translation_status,
            "translation_target": self.feed.translation_target,
            "translated_title": translated_title,
            "translation_title_status": title_status,
            "translation_machine_generated": body_status == "translated",
            "translation_original_preserved": True,
            "language_method": "source_metadata",
        }
        provenance = CollectionProvenance(
            module="finnish-news-collector",
            method="rss+article-fetch+translation",
            visited_url=self.feed.feed_url,
            api_url=canonical,
            input_refs=[self.feed.feed_url, canonical],
            transformations=["rss-atom-parse", "keyword-or-category-filter", "article-fetch", "html-to-markdown", "translation"],
            metadata=metadata,
        )
        record = CanonicalRecord(
            source_url=canonical,
            source_native_ids={"document_id": document_id},
            raw_capture=RawCaptureSection(
                payload=raw_entry,
                content_type="application/feed+json",
                captured_at=self._now(),
            ),
            source=SourceSection(
                platform="rss",
                source_type="news_article",
                author=author,
                created_at=published or None,
                collected_at=self._now(),
                collector="finnish-news-collector",
                collection_method="rss+full-text+translation",
                language=self.feed.language,
                raw_metadata={**metadata, "source_name": self.feed.name},
            ),
            content=ContentSection(
                text=body,
                title=title or None,
                language=self.feed.language,
                translated_text=translated_body or None,
            ),
            intermediate=IntermediateSection(translations=translations),
            provenance=[provenance],
        )
        record.refresh_human_readable()
        return record


def _parse_feed(feed_url: str) -> Any:
    try:
        import feedparser
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("Install laclaugpt-data-collection[feeds] for RSS support") from exc
    return feedparser.parse(feed_url)
