"""A transcript archive must be discovered, not enumerated (#494).

`PodcastTranscriptCollector` was written for one episode page (#450): given a URL, it fetches it, reads
the JSON-LD for the publication date, and stores the page's own transcript. That is exactly right for a
single episode and impossible for a show with a hundred published transcripts -- one manifest row per
episode goes stale on the next upload, and hand-listing the archive is a curation job nobody asked for.

`index_limit` adds discovery: the URL is an index page, and the collector collects transcript pages it
links to, up to a bound. The bound is the point -- a backfill must spread across collection ticks rather
than flood one.

These tests pin the properties that keep discovery honest:

* only links the publisher actually put on the page;
* only the same host, so a "transcript" link cannot walk off-site;
* only transcript-shaped paths, so an index cannot turn into a crawler;
* no duplicates, and never the index page itself;
* the bound is respected, and a single-episode row is unchanged;
* an index with nothing on it says so rather than inventing episodes.
"""
from __future__ import annotations

from laclaugpt_data_collection.collectors.podcast import (
    PodcastTranscriptCollector,
    transcript_links,
)

INDEX = "https://example.org/podcast/"
EPISODE = "https://example.org/adam-frank-transcript"

INDEX_HTML = """
<html><body>
  <a href="/adam-frank-transcript">Adam Frank</a>
  <a href="https://example.org/andrew-scull-transcript/">Andrew Scull</a>
  <a href="https://example.org/adam-frank-transcript">duplicate</a>
  <a href="https://other.example/spoof-transcript">off-site</a>
  <a href="https://example.org/about">about</a>
  <a href="https://example.org/podcast/">self</a>
</body></html>
"""

EPISODE_HTML = """
<html><head>
<script type="application/ld+json">
{"@type":"Article","datePublished":"2026-11-19T04:37:12Z","headline":"Adam Frank",
 "author":{"name":"Lex Fridman"}}
</script></head>
<body><main><p>{text}</p></main></body></html>
""".replace("{text}", "word " * 500)


def _fetch(pages: dict[str, str]):
    def fetch(url: str):
        for key, html in pages.items():
            if url.rstrip("/") == key.rstrip("/"):
                return url, html
        return None

    return fetch


class TestDiscovery:
    def test_only_transcript_links_on_the_same_host_are_taken(self) -> None:
        links = transcript_links(INDEX_HTML, INDEX)
        assert links == [
            "https://example.org/adam-frank-transcript",
            "https://example.org/andrew-scull-transcript",
        ]

    def test_a_plain_page_yields_nothing_rather_than_a_guess(self) -> None:
        assert transcript_links("<html><a href='/about'>about</a></html>", INDEX) == []


class TestIndexCollection:
    def test_one_index_row_produces_one_record_per_episode_up_to_the_bound(self) -> None:
        pages = {INDEX: INDEX_HTML, EPISODE: EPISODE_HTML,
                 "https://example.org/andrew-scull-transcript": EPISODE_HTML}
        result = PodcastTranscriptCollector(INDEX, fetch=_fetch(pages), index_limit=2).collect()

        assert len(result.records) == 2
        assert result.raw_items_seen == 2
        assert {r.source_url for r in result.records} == {
            "https://example.org/adam-frank-transcript",
            "https://example.org/andrew-scull-transcript",
        }

    def test_the_bound_is_respected(self) -> None:
        pages = {INDEX: INDEX_HTML, EPISODE: EPISODE_HTML,
                 "https://example.org/andrew-scull-transcript": EPISODE_HTML}
        result = PodcastTranscriptCollector(INDEX, fetch=_fetch(pages), index_limit=1).collect()
        assert len(result.records) == 1

    def test_no_media_is_ever_requested(self) -> None:
        """Text-only is the whole point: discovery must not reach for audio or video."""
        requested: list[str] = []

        def fetch(url: str):
            requested.append(url)
            return _fetch({INDEX: INDEX_HTML, EPISODE: EPISODE_HTML})(url)

        PodcastTranscriptCollector(INDEX, fetch=fetch, index_limit=1).collect()
        assert all(not u.lower().endswith((".mp3", ".m4a", ".mp4", ".wav")) for u in requested)

    def test_an_index_with_no_transcripts_reports_the_gap(self) -> None:
        result = PodcastTranscriptCollector(
            INDEX, fetch=_fetch({INDEX: "<html><a href='/about'>a</a></html>"}), index_limit=5
        ).collect()
        assert result.records == []
        assert any(w.startswith("no_transcript_links") for w in result.warnings)

    def test_an_unreachable_index_is_a_warning_not_an_empty_success(self) -> None:
        result = PodcastTranscriptCollector(INDEX, fetch=_fetch({}), index_limit=5).collect()
        assert result.records == []
        assert any(w.startswith("index_unreachable") for w in result.warnings)


class TestSingleEpisodeBehaviourIsUnchanged:
    def test_without_index_limit_one_page_is_one_record(self) -> None:
        result = PodcastTranscriptCollector(EPISODE, fetch=_fetch({EPISODE: EPISODE_HTML})).collect()
        assert len(result.records) == 1
        assert result.raw_items_seen == 1

    def test_a_zero_bound_is_the_single_episode_mode(self) -> None:
        result = PodcastTranscriptCollector(
            EPISODE, fetch=_fetch({EPISODE: EPISODE_HTML}), index_limit=0
        ).collect()
        assert len(result.records) == 1
