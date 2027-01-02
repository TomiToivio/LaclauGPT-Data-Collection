"""Text-only mainstream news RSS adapters (#553)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from functools import partial
from typing import Any
from collections.abc import Callable
from urllib.parse import urlsplit

from ..browser_fetch import firefox_fetch
from ..models import CollectionProvenance, NormalizedRecord, canonicalize_source_url
from ..web_fetch import fetch_html_page
from .base import CollectionResult
from .news_sources import NEWS_SOURCES

# The five sources live in one table (`news_sources.py`); this module holds no literals of its own for
# them, and `tests/test_issue553_source_table.py` fails if the two drift apart.
PROFILES = {
    name: (
        str(rule["language"]),
        str(rule["keyword"]),
        str(rule["selector"]),
        bool(rule["match_categories"]),
        str(rule["domain"]),
    )
    for name, rule in NEWS_SOURCES.items()
}


def clean(value: str) -> str:
    from bs4 import BeautifulSoup

    return " ".join(BeautifulSoup(value, "html.parser").get_text(" ", strip=True).split())


def categories(entry: Any) -> list[str]:
    return [clean(str(tag.get("term", ""))) for tag in entry.get("tags", [])]


def qualifies(entry: Any, profile: str) -> bool:
    _, term, _, use_categories, _ = PROFILES[profile]
    tags = categories(entry)
    # Paywall markers come from the shared table (#553): a literal here would be a second source of
    # truth, and the publisher that adds a marker would be collected as if it were free.
    markers = {str(marker).casefold() for marker in NEWS_SOURCES[profile]["paywall_markers"]}  # type: ignore[union-attr]
    if any(tag.casefold() in markers for tag in tags):
        return False
    fields = [clean(str(entry.get(key, ""))) for key in ("title", "summary", "description")]
    if use_categories:
        fields.extend(tags)
    return any(term in field.casefold() for field in fields)


def extract_article(html: str, selector: str) -> str:
    from bs4 import BeautifulSoup
    from markdownify import markdownify

    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one('[itemprop="isAccessibleForFree"][content="false"], [data-paywall="true"]'):
        raise PermissionError("paywalled article")
    body = soup.select_one(selector)
    if body is None:
        return ""
    for node in body.select(
        "script, style, nav, aside, footer, iframe, video, audio, img, picture, figure, button, .advertisement, .related-articles"
    ):
        node.decompose()
    return str(markdownify(str(body), heading_style="ATX")).strip()


def _translate_chunks(text: str, language: str) -> str:
    from deep_translator import GoogleTranslator

    translator = GoogleTranslator(source=language, target="en")
    translated = []
    for paragraph in text.split("\n\n"):
        if not paragraph.strip():
            translated.append(paragraph)
            continue
        chunks = []
        rest = paragraph
        while rest:
            end = min(len(rest), 4000)
            if end < len(rest):
                end = rest.rfind(" ", 0, end) or end
                if end <= 0:
                    end = 4000
            value = translator.translate(rest[:end])
            if not value:
                raise ValueError("empty translation")
            chunks.append(value)
            rest = rest[end:].lstrip()
        translated.append(" ".join(chunks))
    return "\n\n".join(translated)


def translate(text: str, language: str) -> str:
    """Bound the translator subprocess: deep-translator 1.11 has no HTTP timeout."""
    code = (
        "import json,sys; from laclaugpt_data_collection.collectors.news "
        "import _translate_chunks; print(json.dumps(_translate_chunks(*json.load(sys.stdin))))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        input=json.dumps([text, language]),
        capture_output=True,
        text=True,
        timeout=90,
        check=True,
    )
    return str(json.loads(result.stdout))


def _fetch_article(
    url: str,
    selector: str,
    *,
    allowed: Callable[[str], bool],
) -> tuple[str, str, str] | None:
    """Fetch one news article, trying HTTP before the browser.

    Returns ``(canonical_url, markdown, transport)`` or ``None``. Keeping the
    fallback here makes the collection loop about selection and record building,
    while this function owns the one policy that matters: a page is accepted
    only when its final URL is still on the publisher's domain.
    """
    for mode in ("http", "browser"):
        fetched = fetch_html_page(
            url,
            fetch_profile=mode,
            browser_fetch=partial(firefox_fetch, text_only=True),
        )
        if fetched and allowed(fetched[0]):
            body = extract_article(fetched[1], selector)
            if body:
                return canonicalize_source_url(fetched[0]), body, mode
    return None


def collect_news(
    feed_url: str,
    profile: str,
    *,
    limit: int,
    seen: set[str],
    already_collected: Callable[[str], bool] = lambda _: False,
    claim_url: Callable[[str], bool] = lambda _: True,
) -> CollectionResult:
    from .rss import parse_configured_feed

    language, _, selector, _, domain = PROFILES[profile]
    result = CollectionResult()
    try:
        parsed = parse_configured_feed(feed_url)
    except OSError as exc:
        result.warnings.append(f"{profile}: feed transport failure ({type(exc).__name__})")
        return result
    if (getattr(parsed, "status", None) or 200) >= 400:
        result.warnings.append(f"{profile}: feed HTTP failure")
        return result

    def allowed(url: str) -> bool:
        host = urlsplit(url).hostname or ""
        return urlsplit(url).scheme == "https" and (host == domain or host.endswith("." + domain))

    for entry in parsed.entries:
        if len(result.records) >= limit:
            break
        if not qualifies(entry, profile):
            continue
        url = canonicalize_source_url(str(entry.get("link", "")))
        if not allowed(url) or url in seen or already_collected(url):
            continue
        if not claim_url(url):
            continue
        try:
            fetched_article = _fetch_article(url, selector, allowed=allowed)
            if fetched_article is None:
                result.warnings.append(f"{profile}: article retrieval failed: {url}")
                continue
            url, body, transport = fetched_article
            if url in seen or already_collected(url):
                continue
            title = clean(str(entry.get("title", "")))
            record = NormalizedRecord(
                document_id=hashlib.sha256(url.encode()).hexdigest(),
                platform="rss",
                source_url=url,
                text=body,
                author=str(entry.get("author", "")),
                language=language,
                timestamp=str(entry.get("published") or entry.get("updated") or ""),
                collected_at=datetime.now(UTC).isoformat(),
                raw_payload=dict(entry),
                raw_content_type="application/feed+json",
                collection_provenance=CollectionProvenance(
                    module="mainstream-news-rss",
                    visited_url=feed_url,
                    api_url=url,
                    transformations=["rss-filter", "article-markdown"],
                    metadata={"text_completeness": "full_text", "transport": transport},
                ),
            )
            record.content.title = title
            record.source.raw_metadata["categories"] = categories(entry)
            try:
                english = translate(body, language)
                english_title = translate(title, language) if title else ""
                record.content.translated_text = english
                record.intermediate.translations.append(
                    {
                        "language": "en",
                        "source_language": language,
                        "title": english_title,
                        "backend": "google/deep-translator",
                    }
                )
                record.source.raw_metadata["translation_status"] = "complete"
            except Exception:
                record.source.raw_metadata["translation_status"] = "retry"
                result.warnings.append(f"{profile}: translation failed: {url}")
            result.records.append(record)
            seen.add(url)
        except PermissionError:
            continue
        except Exception as exc:
            result.warnings.append(f"{profile}: article failed ({type(exc).__name__}): {url}")
    return result
