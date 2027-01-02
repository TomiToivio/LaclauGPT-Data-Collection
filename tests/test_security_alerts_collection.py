"""Regression tests for the CodeQL findings closed in this change (collection).

* ``py/nosql-injection`` — a record's ``source_url`` reached ``find_one``/``update_one``
  as whatever the captured payload carried. A string is data to MongoDB, but a document
  is read as a nested query and can carry ``$ne``/``$gt``; every query now goes through
  ``database.source_identity``, which refuses containers and returns a stripped string.
* ``py/polynomial-redos`` — the universal-data block was extracted with a lazy
  ``.*?</script>`` regex over a whole page. It is now located with three ``str.find``
  calls, which answer the same question in linear time.
* ``py/incomplete-url-substring-sanitization`` — a manifest row was classified as a
  Google News feed by ``"news.google.com" in url``; the helper in the test module now
  compares the parsed host.

Fixtures are invented; no corpus content, credential or real handle is used.
"""

from __future__ import annotations

import pytest

from collection.tiktok import database, diagnosis, ingest, schema
from collection.tiktok.config import Settings


def record(**overrides):
    base = schema.build(
        source_url="https://www.tiktok.com/@synthetic/video/7300000000000000001",
        source_type="tiktok",
        source_reason="synthetic",
        source_project=["AI26"],
        source_text="synthetic text",
        source_author="synthetic",
    )
    base.update(overrides)
    return base


def settings(**overrides) -> Settings:
    values = dict(
        dataset="synthetic",
        enabled=True,
        max_videos=10,
        accounts=("synthetic",),
        searches=(),
        hashtags=(),
        download=False,
        upload_to_allas=False,
        parallel_downloads=1,
        database="synthetic",
        collection="laclaugpt_data_collection",
        analysis_collection="laclaugpt_data_analysis",
        project="AI26",
        reason="synthetic",
        staging_dir="/tmp",
    )
    values.update(overrides)
    return Settings(**values)


class TestSourceIdentityIsAPlainString:
    def test_a_string_is_stripped(self):
        assert database.source_identity("  https://example.org/a  ") == "https://example.org/a"

    @pytest.mark.parametrize(
        "value",
        [{}, {"$ne": None}, [], ["https://example.org"], ("a",), set(), frozenset(), ""],
    )
    def test_a_document_sequence_or_blank_is_refused(self, value):
        with pytest.raises(ValueError, match="source_url"):
            database.source_identity(value)

    def test_store_refuses_a_document_valued_source_url_before_querying(self):
        import mongomock

        collection = mongomock.MongoClient().db.records
        with pytest.raises(ValueError, match="source_url"):
            ingest.store([record(source_url={"$ne": None})], settings=settings(), collection=collection)
        assert collection.count_documents({}) == 0

    def test_a_normal_record_still_upserts_and_is_skipped_for_media(self):
        import mongomock

        collection = mongomock.MongoClient().db.records
        summary = ingest.store([record()], settings=settings(), collection=collection)
        assert summary["inserted"] == 1
        assert collection.count_documents({}) == 1
        assert collection.find_one({})["source_url"] == record()["source_url"]


    def test_every_source_url_lookup_uses_the_equality_operator(self):
        """The pinned query shape: ``{"source_url": {"$eq": value}}``.

        A bare value in a Mongo filter is read as data only when it is a scalar; the
        explicit ``$eq`` form is the shape CodeQL recognises as safe against a nested
        query document (and the same match in MongoDB).
        """
        import mongomock

        seen = []

        class Recording:
            def __init__(self, inner):
                self._inner = inner

            def find_one(self, query, *args, **kwargs):
                seen.append(query)
                return self._inner.find_one(query, *args, **kwargs)

            def __getattr__(self, name):
                return getattr(self._inner, name)

        collection = Recording(mongomock.MongoClient().db.records)
        ingest.store([record()], settings=settings(), collection=collection)
        filters = [
            query["source_url"]
            for query in seen
            if isinstance(query, dict) and "source_url" in query
        ]
        assert filters, "expected source_url lookups"
        assert all(value == {"$eq": record()["source_url"]} for value in filters)


class TestUniversalDataExtraction:
    PAGE = (
        "<html><head></head><body>"
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
        '{"__DEFAULT_SCOPE__": {"webapp.video-detail": {"statusCode": 0}}}'
        "</script></body></html>"
    )

    def test_the_block_is_parsed(self):
        scope = diagnosis._scope(self.PAGE)
        assert scope["webapp.video-detail"]["statusCode"] == 0

    def test_a_page_without_the_block_returns_an_empty_scope(self):
        assert diagnosis._scope("<html>nothing here</html>") == {}

    def test_an_unterminated_block_returns_an_empty_scope(self):
        page = self.PAGE.split("</script>")[0]
        assert diagnosis._scope(page) == {}

    def test_a_large_unterminated_page_is_answered_quickly(self):
        import time

        page = (
            '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
            + ">" * 200_000
            + "<div>" * 50_000
        )
        started = time.monotonic()
        assert diagnosis._scope(page) == {}
        assert time.monotonic() - started < 1.0
