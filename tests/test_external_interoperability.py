from __future__ import annotations

import json
from pathlib import Path

import pytest

from laclaugpt_data_collection.integrations.interoperability import (
    FIELD_MAPPINGS,
    export_4cat_projection,
    import_4cat_dataset,
    import_4cat_record,
    import_dats_document,
    import_zeeschuimer_record,
    read_external_records,
    write_records,
)
from laclaugpt_data_collection.storage.local import SQLiteRecordStore

from tests.fixtures import fourcat_import_v1 as fourcat_fixture
from tests.fixtures import zeeschuimer_import_v1 as zeeschuimer_fixture

FIXTURES = Path(__file__).parent / "fixtures"


def _write_fixture(tmp_path: Path, name: str, text: str) -> Path:
    """Materialize raw fixture text (NDJSON/CSV) to a temp file for parsing.

    The raw texts live in ``*_v1.py`` fixture modules because the public-tree
    policy forbids tracking ``*.ndjson``/``*.csv`` files in the repository.
    """
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_4cat_import_preserves_identity_unicode_media_and_provenance(tmp_path) -> None:
    row = {
        "id": "p-1",
        "platform": "telegram",
        "url": "https://example.test/post/1?utm_source=fixture",
        "author": "tutkija",
        "timestamp": "2026-09-17T08:00:00Z",
        "collected_at": "2026-09-17T08:05:00Z",
        "language": "fi",
        "text": "tekoälyä ja demokratiaa — żółw 🐢",
        "media": [{"type": "image", "url": "https://example.test/image.jpg"}],
        "sampling": {"query": "tekoäly", "mode": "search"},
    }

    record = import_4cat_record(row)

    assert record.source_url == "https://example.test/post/1"
    assert record.source_native_ids["4cat_id"] == "p-1"
    assert record.source.created_at == "2026-09-17T08:00:00+00:00"
    assert record.source.collected_at == "2026-09-17T08:05:00+00:00"
    assert record.content.text.endswith("🐢")
    assert record.content.media_references[0].kind == "image"
    assert record.raw_capture.payload == row
    assert record.provenance[0].metadata["external_tool"] == "4cat"
    assert record.provenance[0].metadata["sampling"]["query"] == "tekoäly"

    projection = export_4cat_projection(record)
    assert projection["id"] == "p-1"
    assert projection["text"] == row["text"]
    assert projection["laclaugpt_schema_version"] == record.schema_version

    output = tmp_path / "fourcat.jsonl"
    write_records([record], output, projection="4cat")
    loaded = json.loads(output.read_text(encoding="utf-8").strip())
    assert loaded["url"] == record.source_url


def test_4cat_requires_stable_identity() -> None:
    with pytest.raises(ValueError, match="URL or stable external ID"):
        import_4cat_record({"text": "orphan"})


def test_zeeschuimer_import_keeps_capture_time_distinct_from_source_time() -> None:
    payload = {
        "platform": "x",
        "timestamp_collected": 1_789_632_600_000,
        "query": "AGI",
        "data": {
            "rest_id": "123",
            "url": "https://example.test/x/123",
            "created_at": "2026-09-17T07:00:00Z",
            "username": "example",
            "text": "captured post",
        },
    }

    record = import_zeeschuimer_record(payload)

    assert record.source_native_ids["zeeschuimer_id"] == "123"
    assert record.source.created_at == "2026-09-17T07:00:00+00:00"
    assert record.source.collected_at != record.source.created_at
    assert record.provenance[0].metadata["sampling"]["query"] == "AGI"
    assert record.raw_capture.metadata["external_tool"] == "zeeschuimer"


def test_dats_document_import_preserves_project_and_document_ids() -> None:
    document = {
        "id": "doc-7",
        "project_id": "project-2",
        "title": "Interview note",
        "text": "Monikielinen dokumentti",
        "language": "fi",
        "file": "documents/doc-7.txt",
        "metadata": {"author": "Researcher", "type": "text"},
    }

    record = import_dats_document(document)

    assert record.source_url == "dats:project-2:doc-7"
    assert record.source_native_ids == {
        "dats_document_id": "doc-7",
        "dats_project_id": "project-2",
    }
    assert record.content.file_references == ["documents/doc-7.txt"]
    assert record.raw_capture.metadata["codes_and_annotations_imported"] is False
    assert record.source.raw_metadata["dats_metadata"]["author"] == "Researcher"


def test_read_external_records_supports_ndjson_and_deduplicates_by_canonical_url(tmp_path) -> None:
    source = tmp_path / "capture.ndjson"
    source.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "id": "1",
                        "url": "https://example.test/a?utm_campaign=x",
                        "text": "first",
                    }
                ),
                json.dumps(
                    {
                        "id": "2",
                        "url": "https://example.test/a",
                        "text": "second",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    records = read_external_records(source, tool="4cat")

    assert len(records) == 2
    assert records[0].dedup_key == records[1].dedup_key


def test_write_canonical_csv_serializes_nested_fields(tmp_path) -> None:
    record = import_4cat_record(
        {"id": "p-2", "platform": "forum", "text": "hello", "author": "x"}
    )
    path = tmp_path / "records.csv"

    write_records([record], path)

    content = path.read_text(encoding="utf-8")
    assert "source_native_ids" in content
    assert "4cat_id" in content


def test_parquet_error_is_actionable_without_optional_dependency(tmp_path, monkeypatch) -> None:
    record = import_4cat_record(
        {
            "id": "p-3",
            "text": "hello",
            # Keep nested metadata non-empty so current PyArrow can materialize the
            # canonical struct while this test exercises Parquet dependency handling.
            "sampling": {"mode": "fixture"},
        }
    )

    # The environment may or may not have pyarrow. This test only verifies successful
    # export when present; absence is covered by the explicit RuntimeError branch.
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        with pytest.raises(RuntimeError, match="optional 'interop' dependency"):
            write_records([record], tmp_path / "records.parquet")
    else:
        write_records([record], tmp_path / "records.parquet")
        assert (tmp_path / "records.parquet").exists()


def test_zeeschuimer_ndjson_fixture_maps_lines_and_keeps_provenance(tmp_path) -> None:
    zeeschuimer_file = _write_fixture(
        tmp_path, "zeeschuimer_import_v1.ndjson", zeeschuimer_fixture.NDJSON_TEXT
    )
    records = read_external_records(zeeschuimer_file, tool="zeeschuimer")

    assert len(records) == 3
    assert [record.source_native_ids["zeeschuimer_id"] for record in records] == [
        "fixture-zs-1",
        "fixture-zs-2",
        "fixture-zs-3",
    ]
    for record in records:
        assert record.provenance[0].metadata["external_tool"] == "zeeschuimer"
        assert record.provenance[0].metadata["sampling"]["query"].startswith("SYNTHETIC FIXTURE")
        assert record.raw_capture.metadata["external_tool"] == "zeeschuimer"
        # Browser capture time stays distinct from source-created time.
        assert record.source.collected_at != record.source.created_at
        assert record.content.text.startswith("SYNTHETIC FIXTURE")
    # Media envelopes normalize into media references; text-only lines stay text-only.
    assert len(records[0].content.media_references) == 1
    assert records[0].content.media_references[0].kind == "external"
    assert len(records[1].content.media_references) == 2
    assert records[2].content.media_references == []


def test_fourcat_csv_fixture_rows_map_with_native_ids_and_projections(tmp_path) -> None:
    fourcat_csv_file = _write_fixture(
        tmp_path, "fourcat_import_v1.csv", fourcat_fixture.CSV_TEXT
    )
    records = read_external_records(fourcat_csv_file, tool="4cat")

    assert len(records) == 2
    assert records[0].source_native_ids["4cat_id"] == "fourcat-fx-1"
    assert records[0].source_url == "https://example.test/telegram/fourcat-fx-1"
    assert records[0].content.text.endswith("🐢")
    assert records[0].content.media_references[0].kind == "external"
    assert records[0].provenance[0].metadata["external_tool"] == "4cat"
    # A bare CSV query column has no canonical slot: it survives raw, not hoisted.
    payload = records[0].raw_capture.payload
    assert payload is not None
    assert payload["query"] == "tekoäly"
    assert "sampling" not in records[0].provenance[0].metadata
    # The second row has no media column value: no media references are invented.
    assert records[1].content.media_references == []


def test_fourcat_dataset_import_propagates_dataset_provenance() -> None:
    document = json.loads((FIXTURES / "fourcat_dataset_v1.json").read_text(encoding="utf-8"))
    records = import_4cat_dataset(document)

    assert len(records) == 2
    for record in records:
        provenance = record.provenance[0].metadata
        assert provenance["external_tool"] == "4cat"
        assert provenance["dataset_key"] == "fixture-dataset-key-0001"
        assert provenance["sampling"]["query"] == "tekoäly"
        assert provenance["sampling"]["board"] == "synthetic-board"
        assert record.source.raw_metadata["dataset"]["dataset_key"] == "fixture-dataset-key-0001"
        assert record.source_native_ids["4cat_id"].startswith("fourcat-fx-ds-")
        assert record.content.text.startswith("SYNTHETIC FIXTURE")


def test_reimport_is_stable_and_upsert_never_duplicates(tmp_path) -> None:
    zeeschuimer_file = _write_fixture(
        tmp_path, "zeeschuimer_import_v1.ndjson", zeeschuimer_fixture.NDJSON_TEXT
    )
    fourcat_csv_file = _write_fixture(
        tmp_path, "fourcat_import_v1.csv", fourcat_fixture.CSV_TEXT
    )
    fourcat_dataset_file = FIXTURES / "fourcat_dataset_v1.json"

    def import_all() -> list:
        records = read_external_records(zeeschuimer_file, tool="zeeschuimer")
        records += read_external_records(fourcat_csv_file, tool="4cat")
        dataset = json.loads(fourcat_dataset_file.read_text(encoding="utf-8"))
        records += import_4cat_dataset(dataset)
        return records

    first_import = import_all()
    second_import = import_all()

    # Stable dedup keys: the same external material always maps to the same identity.
    assert [record.dedup_key for record in first_import] == [
        record.dedup_key for record in second_import
    ]
    assert len({record.dedup_key for record in first_import}) == len(first_import)

    # Re-importing never duplicates records in an upserting store.
    store = SQLiteRecordStore(tmp_path / "reimport.sqlite3")
    store.upsert_many(first_import)
    store.upsert_many(second_import)
    stored = store.all()
    assert len(stored) == len(first_import)
    assert len({record.dedup_key for record in stored}) == len(stored)
    assert store.upsert(first_import[0]) is False  # already present, nothing new


def test_flat_projection_loses_envelope_fields_but_raw_capture_keeps_them() -> None:
    row = {
        "id": "fx-loss-1",
        "url": "https://example.test/loss/fx-loss-1",
        "text": "SYNTHETIC FIXTURE: field-loss check",
        "thread_level": 3,  # 4CAT-specific column with no canonical slot
        "notes": {"researcher": "fixture"},
    }
    record = import_4cat_record(row)

    # The lossless native container keeps every input field on the canonical record.
    payload = record.raw_capture.payload
    assert payload is not None
    assert payload["thread_level"] == 3
    assert payload["notes"] == {"researcher": "fixture"}

    # The deliberately flat interchange projection is the only lossy surface.
    projection = export_4cat_projection(record)
    assert projection["id"] == "fx-loss-1"
    assert projection["url"] == record.source_url
    assert projection["text"] == row["text"]
    assert "thread_level" not in projection
    assert "notes" not in projection
    assert "laclaugpt_provenance" in projection


def test_missing_fields_degrade_gracefully_across_adapters() -> None:
    record = import_4cat_record({"url": "https://example.test/sparse/1"})
    assert record.content.text == ""
    assert record.content.title is None
    assert record.content.media_references == []

    sparse_zeeschuimer = {
        "url": "https://example.test/sparse/2",
        "data": {"rest_id": "fixture-zs-sparse", "created_at": "2026-09-17T07:00:00Z"},
    }
    record = import_zeeschuimer_record(sparse_zeeschuimer)
    assert record.content.text == ""
    assert record.source_native_ids["zeeschuimer_id"] == "fixture-zs-sparse"

    records = import_4cat_dataset(
        {
            "dataset": {"key": "fx-empty"},
            "items": [{"id": "i1", "url": "https://example.test/i/1"}],
        }
    )
    assert len(records) == 1
    assert records[0].content.text == ""
    assert records[0].provenance[0].metadata["dataset_key"] == "fx-empty"


def test_field_mappings_document_native_vs_projected_fields() -> None:
    assert set(FIELD_MAPPINGS) == {"zeeschuimer", "4cat"}
    for tool, mapping in FIELD_MAPPINGS.items():
        documentation = " ".join(mapping.values())
        assert "native" in documentation
        assert "projected" in documentation
        assert "raw_capture.payload" in documentation
