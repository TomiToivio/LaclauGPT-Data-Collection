"""Issue #553: Finnish/Swedish AI-news filtering, full text and translation."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from laclaugpt_data_collection.collectors.finnish_news import (
    FinnishNewsCollector,
    FinnishNewsFeed,
    _extract_author,
    extract_body,
    html_to_markdown,
    translate_text,
)

Yle = FinnishNewsFeed(
    name="yle_uutiset_ai",
    feed_url="https://yle.example/rss",
    language="fi",
    keyword="tekoäly",
    match_categories=True,
    body_selector="article",
)
HS = FinnishNewsFeed(
    name="hs_ai",
    feed_url="https://hs.example/rss",
    language="fi",
    keyword="tekoäly",
    match_categories=False,
    paywall_category="Tilaajille",
    body_selector="article",
)
IL = FinnishNewsFeed(
    name="iltalehti_ai",
    feed_url="https://il.example/rss",
    language="fi",
    keyword="tekoäly",
    body_selector="div.article-body",
)
IS = FinnishNewsFeed(
    name="ilta_sanomat_ai",
    feed_url="https://is.example/rss",
    language="fi",
    keyword="tekoäly",
    body_selector="section.article-body",
)


def _entry(**overrides: Any) -> SimpleNamespace:
    values = {
        "link": "https://news.example/a",
        "title": "Tekoäly mullistaa työn",
        "summary": "<![CDATA[ Uusi tekoälymalli herättää keskustelua. ]]>",
        "published": "2026-12-01T06:00:00+02:00",
        "author": "Toimitus",
        "tags": [],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _parsed(*entries: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(entries=list(entries), feed={"language": "fi"}, bozo=False, status=200)


ARTICLE = """
<html><body><nav>Etusivu</nav><article>
<h1>Tekoäly ja työ</h1>
<p>Ensimmäinen kappale <a href="/tausta">taustasta</a>. Tämä kappale on riittävän pitkä, jotta
artikkelin rungon pituus ei jää testin lyhyen esimerkin varaan, vaan vastaa oikeaa uutistekstiä.</p>
<p>Toinen kappale. Myös tässä on tarpeeksi sisältöä täyden artikkelin kuvaamiseen ilman, että
testi mittaa vain otsikkoa tai RSS-lyhennettä.</p>
<script>track()</script>
</article><footer>Mainos</footer></body></html>
"""
BODY_DIV = ('<div class="article-body"><p>Iltalehden artikkeli. Tässä on riittävästi tekstiä, '
            'jotta täyden artikkelin rungon pituus ylittää turvakynnyksen ja testi mittaa '
            'valittua artikkeliselektoria eikä pelkkää otsikkoa. Lisäteksti varmistaa, että '
            'rungon pituus ylittää collectorin turvakynnyksen.</p></div>')
BODY_SECTION = ('<section class="article-body"><p>Ilta-Sanomien artikkeli. Tässä on riittävästi '
                'tekstiä, jotta täyden artikkelin rungon pituus ylittää turvakynnyksen ja testi '
                'mittaa valittua artikkeliselektoria eikä pelkkää otsikkoa. Lisäteksti varmistaa, '
                'että rungon pituus ylittää collectorin turvakynnyksen.</p></section>')


def _collector(feed: FinnishNewsFeed, parsed: SimpleNamespace, *, fetches: list[str] | None = None,
               translator: Any = None) -> FinnishNewsCollector:
    pages = {
        "https://news.example/a": ARTICLE,
        "https://news.example/il": BODY_DIV,
        "https://news.example/is": BODY_SECTION,
    }

    def fetch(url: str, **_: Any) -> tuple[str, str, str]:
        if fetches is not None:
            fetches.append(url)
        return url, pages[url], "httpx"

    return FinnishNewsCollector(
        feed,
        parse_feed=lambda _url: parsed,
        fetch_article=fetch,
        translator=translator or (lambda text, _src, _dst: "EN " + text),
        now=lambda: "2026-12-01T06:05:00+00:00",
    )


def test_yle_accepts_category_only_match() -> None:
    entry = _entry(title="Otsikko ilman avainsanaa", summary="Lyhyt kuvaus", tags=[{"term": "Tekoäly"}])
    record = _collector(Yle, _parsed(entry)).collect().records[0]
    assert record.content.title == "Otsikko ilman avainsanaa"
    assert record.provenance[0].metadata["categories"] == ["Tekoäly"]
    assert record.provenance[0].metadata["text_completeness"] == "full_text"


def test_hs_paywall_category_is_excluded_before_fetch() -> None:
    fetches: list[str] = []
    paywalled = _entry(link="https://news.example/paywalled", tags=[{"term": " Tilaajille "}])
    free = _entry(link="https://news.example/a", tags=[])
    result = _collector(HS, _parsed(paywalled, free), fetches=fetches).collect()
    assert [record.source_url for record in result.records] == ["https://news.example/a"]
    assert fetches == ["https://news.example/a"]
    assert any("paywalled" in warning for warning in result.warnings)


def test_hs_category_alone_does_not_qualify() -> None:
    entry = _entry(title="Otsikko", summary="Kuvaus", tags=[{"term": "Tekoäly"}])
    result = _collector(HS, _parsed(entry)).collect()
    assert result.records == []


def test_case_insensitive_matching_and_multiple_categories() -> None:
    entry = _entry(title="TEKOÄLY ja yhteiskunta", summary="Kuvaus",
                   tags=[{"term": "Politiikka"}, {"term": "Teknologia"}])
    record = _collector(HS, _parsed(entry)).collect().records[0]
    assert record.content.title == "TEKOÄLY ja yhteiskunta"
    assert record.provenance[0].metadata["categories"] == ["Politiikka", "Teknologia"]


def test_browser_fallback_is_exercised_when_http_returns_nothing(monkeypatch) -> None:
    from laclaugpt_data_collection import web_fetch
    from laclaugpt_data_collection.collectors.finnish_news import _default_fetch

    monkeypatch.setattr(web_fetch, "fetch_html_page_with_transport", lambda _url: None)
    monkeypatch.setattr(web_fetch, "fetch_html_page", lambda _url, **_kwargs: ("https://x/a", ARTICLE))
    fetched = _default_fetch("https://x/a", profile="http", browser_fallback=True)
    assert fetched == ("https://x/a", ARTICLE, "firefox")


def test_iltalehti_and_ilta_sanomat_selectors() -> None:
    il_entry = _entry(link="https://news.example/il")
    is_entry = _entry(link="https://news.example/is")
    il = _collector(IL, _parsed(il_entry)).collect().records[0]
    is_record = _collector(IS, _parsed(is_entry)).collect().records[0]
    assert "Iltalehden artikkeli" in il.content.text
    assert "Ilta-Sanomien artikkeli" in is_record.content.text


def test_markdown_keeps_headings_paragraphs_and_links() -> None:
    body = extract_body(ARTICLE, "article")
    assert "# Tekoäly ja työ" in body
    assert "Ensimmäinen kappale" in body
    assert "[taustasta](/tausta)" in body
    assert "track()" not in body
    assert "Mainos" not in body


def test_translation_is_stored_with_original() -> None:
    record = _collector(Yle, _parsed(_entry())).collect().records[0]
    assert record.content.text.startswith("# Tekoäly")
    assert record.content.translated_text.startswith("EN # Tekoäly")
    assert record.intermediate.translations[0]["field"] == "title"
    assert record.provenance[0].metadata["translation_status"] == "translated"
    assert record.provenance[0].metadata["retrieval_transport"] == "httpx"


def test_translation_failure_keeps_original_and_marks_status() -> None:
    def broken(_text: str, _src: str, _dst: str) -> str:
        raise TimeoutError("synthetic timeout")

    record = _collector(Yle, _parsed(_entry()), translator=broken).collect().records[0]
    assert record.content.text.startswith("# Tekoäly")
    assert record.content.translated_text is None
    assert record.provenance[0].metadata["translation_status"] == "failed"
    assert record.intermediate.translations[1]["status"] == "failed"


def test_failed_article_fetch_is_a_warning_not_an_excerpt_record() -> None:
    def unavailable(_url: str, **_: Any) -> None:
        return None

    collector = FinnishNewsCollector(
        Yle,
        parse_feed=lambda _url: _parsed(_entry()),
        fetch_article=unavailable,
        translator=lambda text, _src, _dst: text,
    )
    result = collector.collect()
    assert result.records == []
    assert any("article fetch failed" in warning for warning in result.warnings)


def test_missing_article_element_is_a_warning_not_a_fallback() -> None:
    collector = FinnishNewsCollector(
        Yle,
        parse_feed=lambda _url: _parsed(_entry()),
        fetch_article=lambda _url, **_kwargs: (
            "https://news.example/a",
            "<html><body><p>Ei artikkelia.</p></body></html>",
            "httpx",
        ),
        translator=lambda text, _src, _dst: text,
    )
    result = collector.collect()
    assert result.records == []
    assert any("article body missing/empty" in warning for warning in result.warnings)


def test_duplicate_urls_across_feeds_are_skipped() -> None:
    first = _entry(link="https://news.example/a")
    second = _entry(link="https://news.example/a", title="Tekoäly toistuu")
    result = _collector(Yle, _parsed(first, second)).collect()
    assert len(result.records) == 1


def test_translation_chunking_preserves_paragraphs() -> None:
    calls: list[str] = []

    def fake(text: str, _src: str, _dst: str) -> str:
        calls.append(text)
        return text.upper()

    out, status, detail = translate_text(
        "Ensimmäinen kappale.\n\nToinen kappale.", source="fi", target="en", translator=fake
    )
    assert status == "translated"
    assert detail == ""
    assert out == "ENSIMMÄINEN KAPPALE.\n\nTOINEN KAPPALE."
    assert calls


def test_translation_retries_a_transient_failure() -> None:
    calls: list[str] = []

    def flaky(text: str, _src: str, _dst: str) -> str:
        calls.append(text)
        if len(calls) == 1:
            raise TimeoutError("synthetic timeout")
        return "ok"

    out, status, detail = translate_text(
        "Tekoäly.", source="fi", target="en", translator=flaky, sleep=lambda _: None
    )
    assert (out, status, detail) == ("ok", "translated", "")
    assert len(calls) == 2


def test_html_to_markdown_strips_scripts() -> None:
    markdown = html_to_markdown("<p>Aihe</p><script>alert(1)</script><p>Loppu</p>")
    assert "Aihe" in markdown
    assert "alert" not in markdown


def test_byline_is_taken_from_article_metadata() -> None:
    assert _extract_author('<meta name="author" content="Inka Haukka">') == "Inka Haukka"
    json_ld = '<script type="application/ld+json">{"author":{"name":"Raisa Mattila"}}</script>'
    assert _extract_author(json_ld) == "Raisa Mattila"


def test_public_manifest_configures_all_five_feeds() -> None:
    import tomllib
    from pathlib import Path

    from laclaugpt_data_collection.server_runner import load_feed_manifest

    path = Path(__file__).resolve().parents[1] / "configs/studies/ai26.sources.example.toml"
    rows = [row for row in load_feed_manifest(path) if row.get("profile") == "finnish_news"]
    assert {row["name"] for row in rows} == {
        "yle_uutiset_ai",
        "svenska_yle_ai",
        "hs_ai",
        "iltalehti_ai",
        "ilta_sanomat_ai",
    }
    by_name = {row["name"]: row for row in rows}
    assert by_name["yle_uutiset_ai"]["match_categories"] is True
    assert by_name["svenska_yle_ai"]["language"] == "sv"
    assert by_name["hs_ai"]["paywall_category"] == "Tilaajille"
    assert by_name["iltalehti_ai"]["body_selector"] == "div.article-body"
    assert by_name["ilta_sanomat_ai"]["body_selector"] == "section.article-body"
    assert all(row["poll_interval_hours"] == 2 for row in rows)
    # The config must remain a valid TOML document for the ordinary loader.
    assert tomllib.loads(path.read_text(encoding="utf-8"))["feed"]


def test_repeated_polling_upserts_by_canonical_url(tmp_path) -> None:
    from laclaugpt_data_collection.storage.local import SQLiteRecordStore

    first = _collector(Yle, _parsed(_entry())).collect().records[0]
    second = _collector(Yle, _parsed(_entry(title="Tekoäly päivittyi"))).collect().records[0]
    store = SQLiteRecordStore(tmp_path / "records.sqlite")
    assert store.upsert(first) is True
    assert store.upsert(second) is False
    assert len(store.all()) == 1


def test_two_hour_cadence_is_honoured_by_the_feed_window() -> None:
    from laclaugpt_data_collection.server_runner import select_feed_window

    feeds = [
        {"name": "ordinary", "priority": "P1"},
        {"name": "finnish", "priority": "P1", "poll_interval_hours": 2},
    ]
    even = select_feed_window(feeds, max_feeds=5, rotation=0, tick_hour=100)
    odd = select_feed_window(feeds, max_feeds=5, rotation=0, tick_hour=101)
    assert {row["name"] for row in even} == {"ordinary", "finnish"}
    assert {row["name"] for row in odd} == {"ordinary"}


def test_rss_runner_dispatches_the_finnish_profile(monkeypatch) -> None:
    from laclaugpt_data_collection import server_runner
    from laclaugpt_data_collection.collectors.base import CollectionResult
    from laclaugpt_data_collection.models import NormalizedRecord

    class FakeCollector:
        def __init__(self, feed, *, seen_urls):
            self.feed = feed
            self.seen_urls = seen_urls

        def collect(self):
            self.seen_urls.add("https://news.example/a")
            return CollectionResult(
                records=[
                    NormalizedRecord(
                        document_id="a",
                        platform="rss",
                        source_url="https://news.example/a",
                        text="Tekoäly",
                    )
                ]
            )

    monkeypatch.setattr(
        "laclaugpt_data_collection.collectors.finnish_news.FinnishNewsCollector",
        FakeCollector,
    )
    records, warnings = server_runner.collect_rss_records(
        [{
            "name": "finnish",
            "feed_url": "https://news.example/rss",
            "profile": "finnish_news",
            "language": "fi",
            "keyword": "tekoäly",
            "arena": "parliamentary",
        }],
        collection_id="ai26",
        worker_id="test",
        per_feed_limit=5,
    )
    assert not warnings
    assert records[0].source.raw_metadata["source_name"] == "finnish"
    assert records[0].source.raw_metadata["arena"] == "parliamentary"
