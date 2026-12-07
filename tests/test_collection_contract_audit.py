"""Offline audit query and privacy tests."""
from tools.audit_collection_contract import FIELDS, audit, empty


class FakeCollection:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def aggregate(self, pipeline, **kwargs):
        self.calls.append((pipeline, kwargs))
        return next(self.replies)


def test_audit_summary_excludes_record_ids():
    collection = FakeCollection([
        [{"_id": "private", "total": 10, "source_collected_at": 2}],
        [{"_id": "private", "groups": 1, "excess_records": 2}],
    ])
    result = audit(collection)
    assert result["total"] == 10
    assert result["missing_or_empty"]["source.collected_at"] == 2
    assert result["duplicate_routing_groups"] == 1
    assert result["excess_duplicate_records"] == 2
    assert "private" not in str(result)
    assert set(result["missing_or_empty"]) == set(FIELDS)
    assert all(call[1]["maxTimeMS"] == 30000 for call in collection.calls)


def test_empty_collection():
    collection = FakeCollection([[], []])
    assert audit(collection)["total"] == 0


def test_empty_expression_handles_missing_and_empty_values():
    assert empty("source.url") == {"$in": [{"$ifNull": ["$source.url", None]}, [None, "", [], {}]]}
