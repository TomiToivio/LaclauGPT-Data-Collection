"""Background knowledge for RAG: election context with provenance (#691).

Step 4 can cite background facts (#797). This module is where those facts come
from, and it is deliberately narrow: **public, dated, attributable statements
about institutions, elections and parties** — never about ordinary citizens, and
never a claim about anyone's ideology.

Three sources, in decreasing authority:

| source | what is taken | authority recorded |
|---|---|---|
| ``vaalit.fi`` (Ministry of Justice) | page prose blocks and linked documents | ``oikeusministerio`` + retrieval date + HTTP status |
| ``fi.wikipedia.org`` | lead paragraph, sections, internal links | ``wikipedia-fi`` + revision id + timestamp + CC BY-SA 4.0 |
| an operator's own review file | approved corrections | ``manual-review`` + reviewer + date |

Wikipedia is **secondary, not ground truth**: the fact carries its revision id,
so a later reader can see exactly which sentence the model was shown, and a
correction is a new fact rather than an edit of the old one.

Every fact is a :class:`BackgroundFact` with a stable ``fact_id`` derived from
(source, subject, predicate, object). Re-running a collection is therefore
idempotent: the same page revision produces the same ids, and a new revision
produces new ones, which is what makes "did the background change?" answerable.

Output is JSONL (one fact per line) — the interchange format #691 asks for, and
exactly the shape :mod:`multimodality.rag_context` reads from a fixture. Loading
into FalkorDB belongs to Analysis, which owns the graph.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

#: Sources this module is allowed to read. A URL outside the set is refused rather
#: than fetched: an allowlist that lives in code cannot be widened by a config typo.
ALLOWED_HOSTS = {
    "vaalit.fi",
    "www.vaalit.fi",
    "fi.wikipedia.org",
}

WIKIPEDIA_API = "https://fi.wikipedia.org/w/api.php"
#: Wikimedia asks for a descriptive UA with contact; a generic one gets throttled.
USER_AGENT = "LaclauGPT-research/1.0 (academic research; tomi.toivio@helsinki.fi)"

WIKIPEDIA_LICENSE = "CC BY-SA 4.0"
VAALIT_AUTHORITY = "oikeusministerio"
WIKIPEDIA_AUTHORITY = "wikipedia-fi"


class BackgroundSourceError(RuntimeError):
    """A source refused, misbehaved or returned something unparseable."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fact_id(source: str, subject: str, predicate: str, obj: str) -> str:
    """Stable id from the statement itself; the same sentence twice is one fact."""
    digest = hashlib.sha256(
        "\x1f".join(part.strip().casefold() for part in (source, subject, predicate, obj)).encode(
            "utf-8"
        )
    ).hexdigest()
    return f"bg:{digest[:24]}"


@dataclass
class BackgroundFact:
    """One citable statement plus everything needed to verify it later."""

    subject: str
    predicate: str
    object: str
    source: str
    authority: str
    source_url: str
    language: str = "fi"
    license: str = ""
    revision_id: str = ""
    published: str = ""
    retrieved_at: str = field(default_factory=_now)
    text: str = ""
    kind: str = "statement"
    method: str = "EXTRACTED"
    http_status: str = ""
    fact_id: str = ""

    def __post_init__(self) -> None:
        if not self.fact_id:
            self.fact_id = fact_id(self.source, self.subject, self.predicate, self.object)

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        # The RAG reader (#797) selects these keys from the graph; keeping them flat here
        # means JSONL → graph → prompt needs no translation.
        payload["label"] = payload["subject"]
        payload["claim"] = f"{payload['subject']} — {payload['predicate']}: {payload['object']}"
        return payload


def _clip(text: str, limit: int = 600) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[: cut.rfind(" ")] + "…" if " " in cut else cut


def _check_host(url: str) -> None:
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").casefold()
    if host not in ALLOWED_HOSTS:
        raise BackgroundSourceError(f"source host not allowed: {host or '(none)'}")


# --------------------------------------------------------------------------- HTTP


def _fetch(url: str, *, timeout: float = 30.0) -> tuple[str, int]:
    """GET one allowed URL; return (body, status). Never logs headers or bodies."""
    import httpx

    _check_host(url)
    try:
        response = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )
    except httpx.HTTPError as exc:
        raise BackgroundSourceError(f"{type(exc).__name__} for {url}") from exc
    if response.status_code != 200:
        raise BackgroundSourceError(f"HTTP {response.status_code} for {url}")
    return response.text, response.status_code


# --------------------------------------------------------------------------- Wikipedia


def wikipedia_page(title: str, *, fetch=None) -> dict[str, Any]:
    """Return one page's wikitext plus the revision metadata that identifies it."""
    fetch = fetch or _fetch
    url = (
        f"{WIKIPEDIA_API}?action=query&prop=revisions&titles={title}"
        "&rvprop=ids|timestamp|content|user&rvslots=main&format=json&formatversion=2&rvlimit=1"
    )
    body, _status = fetch(url)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise BackgroundSourceError("wikipedia returned non-JSON") from exc
    pages = ((payload.get("query") or {}).get("pages") or [])
    if not pages or pages[0].get("missing"):
        raise BackgroundSourceError(f"wikipedia page not found: {title}")
    revision = (pages[0].get("revisions") or [{}])[0]
    return {
        "title": pages[0].get("title") or title,
        "revision_id": str(revision.get("revid") or ""),
        "timestamp": str(revision.get("timestamp") or ""),
        "wikitext": ((revision.get("slots") or {}).get("main") or {}).get("content") or "",
    }


_WIKI_REF = re.compile(r"<ref[^>]*>.*?</ref>|<ref[^>]*/>", re.DOTALL)
_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
_WIKI_LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
#: File/Tiedosto blocks and their captions. A caption may itself contain a wiki link
#: (`[[File:x.jpg|thumb|…[[Varsinais-Suomen vaalipiiri]]ssä.]]`), so the block is removed
#: with a depth counter rather than a regex that has to out-guess the nesting.
_WIKI_MEDIA_START = re.compile(r"\[\[(?:File|Tiedosto|Kuva|Image):", re.IGNORECASE)


def _strip_media(wikitext: str) -> str:
    """Drop every file/image block, captions included."""
    out: list[str] = []
    index = 0
    while True:
        match = _WIKI_MEDIA_START.search(wikitext, index)
        if match is None:
            out.append(wikitext[index:])
            return "".join(out)
        out.append(wikitext[index : match.start()])
        depth = 0
        cursor = match.start()
        while cursor < len(wikitext):
            if wikitext.startswith("[[", cursor):
                depth += 1
                cursor += 2
            elif wikitext.startswith("]]", cursor):
                depth -= 1
                cursor += 2
                if depth == 0:
                    break
            else:
                cursor += 1
        index = cursor


def wiki_plaintext(wikitext: str) -> str:
    """Strip the markup that would otherwise reach the model verbatim."""
    text = _strip_media(wikitext)
    text = _WIKI_REF.sub(" ", text)
    text = _TEMPLATE.sub(" ", text)
    text = _WIKI_LINK.sub(lambda m: m.group(2) or m.group(1), text)
    text = re.sub(r"'''?|<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def wikipedia_facts(title: str, *, fetch=None, max_links: int = 40) -> list[BackgroundFact]:
    """Lead paragraph, section headings and linked entities of one page."""
    page = wikipedia_page(title, fetch=fetch)
    prose = wiki_plaintext(page["wikitext"])
    common = dict(
        source="wikipedia",
        authority=WIKIPEDIA_AUTHORITY,
        source_url=f"https://fi.wikipedia.org/wiki/{title}",
        license=WIKIPEDIA_LICENSE,
        revision_id=page["revision_id"],
        published=page["timestamp"],
    )
    facts: list[BackgroundFact] = []

    lead = prose.split("==", 1)[0].strip()
    for sentence in re.split(r"(?<=[.!?])\s+", lead):
        if len(sentence) < 40:
            continue
        facts.append(
            BackgroundFact(
                subject=page["title"],
                predicate="states",
                object=_clip(sentence),
                kind="statement",
                text=_clip(sentence),
                **common,
            )
        )
        break  # one lead sentence per page: the rest of the article is not a definition

    headings = [
        re.sub(r"^=+\s*|\s*=+$", "", line).strip()
        for line in page["wikitext"].splitlines()
        if re.match(r"^==+\s*\S", line)
    ]
    for heading in headings[:12]:
        if len(heading) < 3:
            continue
        facts.append(
            BackgroundFact(
                subject=page["title"],
                predicate="has-section",
                object=heading,
                kind="structure",
                **common,
            )
        )

    seen: set[str] = set()
    for raw, label in _WIKI_LINK.findall(page["wikitext"]):
        target = (label or raw).strip()
        if not target or ":" in raw or target.casefold() in seen:
            continue
        seen.add(target.casefold())
        facts.append(
            BackgroundFact(
                subject=page["title"],
                predicate="links-to",
                object=target,
                kind="entity-link",
                **common,
            )
        )
        if len(seen) >= max_links:
            break
    return facts


# --------------------------------------------------------------------------- vaalit.fi


class _VaalitParser(HTMLParser):
    """Collect h2/h3/p text and anchors from a Liferay page with the standard library.

    ``beautifulsoup4`` is an optional extra in this repository, and a collector that
    cannot run on the base install is a collector that will not run in the field.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.blocks: list[tuple[str, str]] = []
        self.links: list[tuple[str, str]] = []
        self._capture: str | None = None
        self._buffer: list[str] = []
        self._anchor: str | None = None
        self._anchor_text: list[str] = []
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "main":
            self._depth += 1
        if tag in {"h2", "h3", "p"} and self._capture is None:
            self._capture, self._buffer = tag, []
        if tag == "a":
            href = attributes.get("href") or ""
            self._anchor, self._anchor_text = href, []
        if tag == "title" and not self.title:
            self._capture, self._buffer = "title", []

    def handle_endtag(self, tag: str) -> None:
        if tag == "main" and self._depth:
            self._depth -= 1
        if tag == self._capture:
            text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
            if self._capture == "title":
                self.title = text
            else:
                self.blocks.append((tag, text))
            self._capture, self._buffer = None, []
        if tag == "a" and self._anchor is not None:
            label = re.sub(r"\s+", " ", "".join(self._anchor_text)).strip()
            self.links.append((self._anchor, label))
            self._anchor, self._anchor_text = None, []

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._buffer.append(data)
        if self._anchor is not None:
            self._anchor_text.append(data)


def vaalit_facts(url: str = "https://vaalit.fi/eduskuntavaalit", *, fetch=None) -> list[BackgroundFact]:
    """Prose blocks and linked documents of one Ministry of Justice page."""
    _check_host(url)
    fetch = fetch or _fetch
    body, status = fetch(url)
    parser = _VaalitParser()
    parser.feed(body)
    title = (parser.title or "Eduskuntavaalit").split(" - ")[0].strip()

    common = dict(
        source="vaalit.fi",
        authority=VAALIT_AUTHORITY,
        source_url=url,
        license="public-sector information",
        http_status=str(status),
    )
    facts: list[BackgroundFact] = []
    for tag, text in parser.blocks[:61]:
        clipped = _clip(text, 500)
        # A heading names a section; the 60-character floor exists to drop navigation
        # noise from prose, not to erase the section titles that make the page legible.
        if len(clipped) < (3 if tag != "p" else 60):
            continue
        facts.append(
            BackgroundFact(
                subject=title,
                predicate="says" if tag == "p" else "has-section",
                object=clipped,
                kind="statement" if tag == "p" else "structure",
                text=clipped,
                **common,
            )
        )

    for href, label in parser.links:
        if not label or "email-protection" in href or href.startswith(("#", "mailto:")):
            continue
        target = href if href.startswith("http") else f"https://vaalit.fi{href}"
        facts.append(
            BackgroundFact(
                subject=title,
                predicate="publishes",
                object=f"{_clip(label, 160)} <{target}>",
                kind="document-link",
                text=_clip(label, 160),
                **common,
            )
        )
    return facts


# --------------------------------------------------------------------------- writer


def write_jsonl(facts: Iterable[BackgroundFact], path: str | Path, *, mode: int = 0o600) -> dict:
    """Write facts as JSONL, de-duplicated by ``fact_id``; return a small report."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    written = 0
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        for fact in facts:
            if fact.fact_id in seen:
                continue
            seen.add(fact.fact_id)
            handle.write(json.dumps(fact.as_dict(), ensure_ascii=False, sort_keys=True) + "\n")
            written += 1
    target.chmod(mode)
    return {"path": str(target), "facts": written, "mode": oct(mode)}


def collect(
    *, source: str, title: str = "Eduskuntavaalit", url: str = "", fetch=None
) -> list[BackgroundFact]:
    """Dispatch one source by name (``wikipedia`` or ``vaalit``)."""
    if source == "wikipedia":
        return wikipedia_facts(title, fetch=fetch)
    if source == "vaalit":
        return vaalit_facts(url or "https://vaalit.fi/eduskuntavaalit", fetch=fetch)
    raise BackgroundSourceError(f"unknown background source: {source}")


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m laclaugpt_data_collection.background_knowledge --help``."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["wikipedia", "vaalit"], required=True)
    parser.add_argument("--title", default="Eduskuntavaalit")
    parser.add_argument("--url", default="")
    parser.add_argument("--out", type=Path, required=True, help="JSONL output path (mode 600)")
    parser.add_argument("--dry-run", action="store_true", help="fetch and report, write nothing")
    args = parser.parse_args(argv)

    try:
        facts = collect(source=args.source, title=args.title, url=args.url)
    except BackgroundSourceError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    summary = {
        "source": args.source,
        "facts": len(facts),
        "kinds": sorted({fact.kind for fact in facts}),
        "revision": next((f.revision_id for f in facts if f.revision_id), ""),
        "authority": next((f.authority for f in facts), ""),
    }
    if args.dry_run:
        print(json.dumps(summary, indent=2))
        return 0
    report = write_jsonl(facts, args.out)
    print(json.dumps({**summary, **report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
