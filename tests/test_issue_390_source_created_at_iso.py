"""#390: the derived ISO twin of ``source.created_at``, and the backfill that adds it.

The live AI26 store mixes timestamp shapes: 30 419 ISO, 5 472 RFC-2822/epoch/garbage and 1 345
null rows on 2026-12-15. Routing reads ``handoff.published_at`` (always ISO), so nothing broke
silently — but any recency query that sorts or ``$max``es the raw field mis-ranks, because the
strings do not compare as dates.

These contracts pin the two halves of the fix:

1. the write path derives ``source.created_at_iso`` through the canonical parser and **never**
   rewrites the raw string or invents a date;
2. the backfill script classifies an existing row the same way, and its ``$set`` payload touches
   only the derived field.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from laclaugpt_data_collection.models import SourceSection
from laclaugpt_data_collection.realtime import parse_source_time

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "backfill_source_created_at_iso", ROOT / "scripts" / "backfill_source_created_at_iso.py"
)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
sys.modules["backfill_source_created_at_iso"] = module
SPEC.loader.exec_module(module)

RFC2822 = "Wed, 16 Sep 2026 00:34:03 GMT"
RFC2822_OFFSET = "Thu, 10 Sep 2026 17:11:16 +0000"
ISO = "2026-09-16T00:34:03+00:00"
GARBAGE = "],"


# --------------------------------------------------------------------------- #
# write path: SourceSection derives the twin at construction
# --------------------------------------------------------------------------- #


def test_an_rfc_2822_source_time_gains_an_iso_twin_and_keeps_the_raw_string():
    section = SourceSection(created_at=RFC2822)
    assert section.created_at == RFC2822, "the raw source text is never rewritten"
    assert section.created_at_iso == "2026-09-16T00:34:03+00:00"


def test_an_offset_rfc_2822_time_is_the_same_instant():
    section = SourceSection(created_at=RFC2822_OFFSET)
    assert section.created_at_iso == "2026-09-10T17:11:16+00:00"


def test_an_iso_value_gets_a_normalised_twin():
    section = SourceSection(created_at="2026-09-16T00:34:03Z")
    assert section.created_at_iso == "2026-09-16T00:34:03+00:00"


def test_an_epoch_millis_string_is_converted():
    section = SourceSection(created_at="1757980443000")
    assert section.created_at_iso is not None
    assert parse_source_time(section.created_at_iso) is not None


def test_an_unparseable_value_leaves_the_twin_empty_rather_than_inventing_a_date():
    section = SourceSection(created_at=GARBAGE)
    assert section.created_at == GARBAGE
    assert section.created_at_iso is None


def test_a_null_source_time_stays_null():
    section = SourceSection(created_at=None)
    assert section.created_at_iso is None


def test_an_explicit_twin_is_not_overwritten():
    section = SourceSection(created_at=RFC2822, created_at_iso="2026-09-16T00:34:03+00:00")
    assert section.created_at_iso == "2026-09-16T00:34:03+00:00"


# --------------------------------------------------------------------------- #
# backfill: same classification, minimal write
# --------------------------------------------------------------------------- #


def row(*, created_at: str | None = "2026-09-16T00:34:03+00:00", created_at_iso=None, url="https://example.invalid/1"):
    return {
        "source_url": url,
        "source": {"created_at": created_at, "created_at_iso": created_at_iso},
    }


class TestDecide:
    def test_an_rfc_2822_row_would_gain_the_twin(self):
        decision = module.decide(row(created_at=RFC2822))
        assert decision.status == "would_set"
        assert decision.raw == RFC2822
        assert decision.iso == "2026-09-16T00:34:03+00:00"

    def test_a_row_that_already_agrees_is_left_alone(self):
        decision = module.decide(row(created_at=ISO, created_at_iso=ISO))
        assert decision.status == "already_iso"

    def test_a_row_whose_twin_disagrees_is_reclassified_and_says_why(self):
        decision = module.decide(row(created_at=RFC2822, created_at_iso="2020-01-01T00:00:00+00:00"))
        assert decision.status == "would_set"
        assert "disagrees" in decision.reason

    def test_an_unparseable_row_is_reported_and_not_touched(self):
        decision = module.decide(row(created_at=GARBAGE))
        assert decision.status == "unparsable"
        assert decision.iso == ""

    def test_a_null_row_stays_null(self):
        decision = module.decide(row(created_at=None))
        assert decision.status == "null_source_time"

    def test_a_row_without_source_url_is_not_a_research_record(self):
        assert module.decide({"source": {"created_at": RFC2822}}).status == "no_source_url"


def test_the_apply_payload_touches_only_the_derived_field():
    decision = module.decide(row(created_at=RFC2822))
    payload = module.apply_payload(decision)
    assert payload == {"source.created_at_iso": "2026-09-16T00:34:03+00:00"}
    assert "source.created_at" not in payload


def test_summary_counts_each_status():
    decisions = [
        module.decide(row(created_at=ISO)),  # ISO but no twin -> would_set
        module.decide(row(created_at=RFC2822)),
        module.decide(row(created_at=GARBAGE)),
    ]
    counts = module.summarise(decisions)
    assert counts["would_set"] == 2
    assert counts["unparsable"] == 1
    assert "already_iso" not in counts
