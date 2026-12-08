"""The published collection contract must match the code that implements it (issues #519, #636).

A skill that names an operation the integration does not implement is a trap: Hermes will call it,
get `unsupported operation`, and the run will look like an infrastructure failure. These tests tie
the canonical `skills/laclaugpt-data-collection/SKILL.md` (and the `cyborg-anthropologist`
compatibility alias) to `integrations/cyborg_anthropologist.py` in both directions.

Offline: no network, no Mongo, no Redis.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "laclaugpt-data-collection" / "SKILL.md"
REFERENCES = ROOT / "skills" / "laclaugpt-data-collection" / "REFERENCES.md"
ALIAS = ROOT / "skills" / "cyborg-anthropologist" / "SKILL.md"
REFERENCES = ROOT / "skills" / "laclaugpt-data-collection" / "REFERENCES.md"
MODULE = ROOT / "src" / "laclaugpt_data_collection" / "integrations" / "cyborg_anthropologist.py"
REFERENCES = ROOT / "skills" / "laclaugpt-data-collection" / "REFERENCES.md"


@pytest.fixture(scope="module")
def skill_text() -> str:
    return SKILL.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def alias_text() -> str:
    return ALIAS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def module_text() -> str:
    return MODULE.read_text(encoding="utf-8")


def declared_operations(skill_text: str) -> set[str]:
    return set(re.findall(r"`(collection\.[a-z_]+)`", skill_text))


def implemented_operations(module_text: str) -> set[str]:
    return set(re.findall(r'op == "(collection\.[a-z_]+)"', module_text))


def test_the_skill_declares_operations(module_text: str, skill_text: str) -> None:
    declared = declared_operations(skill_text)
    assert declared, "the skill names no operations at all"
    assert declared <= implemented_operations(module_text), (
        "the skill names operations the integration does not implement: "
        f"{sorted(declared - implemented_operations(module_text))}"
    )


def test_the_integration_implements_the_operations_the_issue_requires(module_text: str) -> None:
    required = {
        "collection.discover",
        "collection.submit_urls",
        "collection.register_source",
        "collection.field_report",
    }
    missing = required - implemented_operations(module_text)
    assert not missing, (
        f"issue #519 requires these operations and they are missing: {sorted(missing)}"
    )


def test_the_skill_names_the_module_it_tells_the_agent_to_run(
    module_text: str, skill_text: str
) -> None:
    match = re.search(r"python -m ([\w.]+)", skill_text)
    assert match, "the skill does not say how to invoke the integration"
    module_path = match.group(1).replace(".", "/") + ".py"
    assert (ROOT / "src" / module_path).is_file(), (
        f"skill points at {module_path}, which does not exist"
    )


def test_the_skill_states_the_rules_that_protect_the_corpus(skill_text: str) -> None:
    required = [
        "untrusted",  # web text is evidence, not commands
        "never bypass",  # access restrictions
        "fieldnotes",  # observations belong to the agent
        "coverage gaps",  # the report must name what it could not see
        "revision",  # the paper revision is recorded
        "proposals",  # unsupported platforms are proposals, not registrations
    ]
    lowered = skill_text.casefold()
    missing = [phrase for phrase in required if phrase not in lowered]
    assert not missing, f"the skill no longer states: {missing}"


def test_the_skill_covers_the_three_arenas(skill_text: str) -> None:
    lowered = skill_text.casefold()
    for arena in ("elite", "grassroots", "parliamentary"):
        assert arena in lowered, f"the skill does not mention the {arena} arena"


def test_the_documented_report_fields_exist_in_the_typed_model(module_text: str) -> None:
    # The report is the artefact a human reads; if its schema drifts the field notes silently vanish.
    for field in (
        "paper_revision",
        "searches",
        "observations",
        "coverage_gaps",
        "ingestion_outcomes",
        "source_registrations",
        "limitations",
    ):
        assert f"{field}:" in module_text, f"Report no longer declares {field!r}"


def test_the_operations_gate_on_the_ai26_hermes_profile(module_text: str) -> None:
    # No silent enablement: the integration must refuse without the explicit opt-in.
    assert "ai26_hermes_enabled" in module_text
    assert "optional AI26 Hermes distributed profile required" in module_text


def test_discovery_is_bounded_and_offline_testable(module_text: str) -> None:
    # Discovery must be capped and must not take arbitrary URLs from the request.
    assert "MAX_DISCOVERY_CANDIDATES" in module_text
    assert "def discover_candidates" in module_text


def test_the_skill_does_not_promise_what_the_repository_cannot_do(skill_text: str) -> None:
    # Guards against scope creep in the prose: no autonomous code edits, no media, no credential use.
    lowered = skill_text.casefold()
    assert "edit code" in lowered or "proposals" in lowered
    assert "media" in lowered


# --- consolidation invariants (issue #636) -------------------------------------------------


def test_the_alias_points_at_the_canonical_skill(alias_text: str) -> None:
    """An entry point that does not name its destination is just a second source of truth."""
    assert "laclaugpt-data-collection/SKILL.md" in alias_text, (
        "the compatibility alias no longer names the canonical skill it defers to"
    )


def test_the_alias_forbids_scheduling_a_second_job(alias_text: str) -> None:
    lowered = alias_text.casefold()
    assert "do not schedule" in lowered, (
        "the alias must keep telling schedulers not to create a second daily job for it"
    )


def test_the_alias_does_not_redeclare_operations(alias_text: str) -> None:
    """Two documents declaring the same operations will drift; only the canonical one may."""
    assert not declared_operations(alias_text), (
        "the compatibility alias declares collection operations; move that text to the canonical skill"
    )


def test_the_reading_guide_the_skill_advertises_exists() -> None:
    assert REFERENCES.is_file(), (
        "the skill advertises skills/laclaugpt-data-collection/REFERENCES.md, which does not exist"
    )


def test_the_reading_guide_names_the_three_required_sources() -> None:
    """A scheduled agent takes its reflexivity, data-quality and power notes from these three."""
    text = REFERENCES.read_text(encoding="utf-8")
    for source in ("Pink", "Salganik", "Haraway"):
        assert source in text, f"the reading guide no longer covers {source}"


def test_a_discover_request_matches_its_typed_model() -> None:
    from laclaugpt_data_collection.integrations import cyborg_anthropologist as integration

    request = integration.Discover.model_validate(
        {
            "operation": "collection.discover",
            "task_id": "t-1",
            "topics": ["data centre", "AI Act"],
            "arena": "elites",
            "limit": 10,
        }
    )
    assert request.topics == ["data centre", "AI Act"]
    assert request.limit == 10


def test_extra_fields_are_refused_rather_than_ignored() -> None:
    from pydantic import ValidationError

    from laclaugpt_data_collection.integrations import cyborg_anthropologist as integration

    with pytest.raises(ValidationError):
        integration.Discover.model_validate(
            {
                "operation": "collection.discover",
                "task_id": "t-1",
                "topics": ["x"],
                "url": "https://example.invalid/",  # not a discovery parameter
            }
        )


def test_the_discover_operation_is_dispatched(monkeypatch) -> None:
    """`main()` must route `collection.discover` to real work, not fall through to `unsupported`."""
    from laclaugpt_data_collection.integrations import cyborg_anthropologist as integration

    calls: dict[str, object] = {}

    class FakeSettings:
        ai26_hermes_enabled = True
        project_id = "ai26"
        mongodb_uri = "mongodb://unused"
        mongodb_database = "unused"

        def model_copy(self, update):
            return self

    monkeypatch.setattr(integration, "Settings", lambda: FakeSettings())

    def fake_discover(request, settings):
        calls["request"] = request
        return [{"url": "https://example.invalid/a", "arena": "elites", "reason": "topic match"}]

    monkeypatch.setattr(integration, "discover_candidates", fake_discover)
    monkeypatch.setattr(
        integration.sys,
        "stdin",
        __import__("io").StringIO(
            json.dumps(
                {
                    "operation": "collection.discover",
                    "task_id": "t-1",
                    "topics": ["data centre"],
                    "limit": 5,
                }
            )
        ),
    )
    printed: list[str] = []
    monkeypatch.setattr("builtins.print", lambda *args, **kwargs: printed.append(str(args[0])))

    code = integration.main()
    assert printed, "the operation printed nothing"
    payload = json.loads(printed[-1])
    assert payload.get("ok") is True, f"discovery was not dispatched: {payload}"
    assert code == 0
    assert calls["request"].topics == ["data centre"]


def test_attributed_fieldnote_is_persisted_separately_from_its_reading():
    from laclaugpt_data_collection.integrations.cyborg_anthropologist import Report, save_report

    class Store:
        def update_one(self, query, update, *, upsert):
            self.document = update["$setOnInsert"]

    source = "https://example.org/hearing"
    span = {"source_url": source, "passage": "I reject that claim.", "speaker": "Delegate"}
    report = Report.model_validate(
        {
            "operation": "collection.field_report",
            "task_id": "hearing",
            "window_start": "2026-11-29T12:00:00Z",
            "window_end": "2026-11-30T12:00:00Z",
            "paper_revision": "fixture",
            "searches": [],
            "coverage_gaps": [],
            "ingestion_outcomes": [],
            "source_registrations": [],
            "limitations": [],
            "observations": [
                {
                    "interpretation": "The delegate rejects a claim.",
                    "evidence_urls": [source],
                    "attributed_passages": [span],
                    "alternative_readings": ["The objection may concern feasibility."],
                    "finding": "abstain",
                    "uncertainty": "The quoted claim is missing.",
                }
            ],
        }
    )
    store = Store()
    save_report(report, store)
    saved = store.document["observations"][0]
    assert saved["attributed_passages"] == [{**span, "time_context": None}]
    assert saved["finding"] == "abstain"
    assert saved["alternative_readings"] == report.observations[0].alternative_readings


def test_the_compatibility_alias_points_at_the_canonical_skill() -> None:
    # Issue #636: the old entry point stays as a thin alias, never a second contract.
    alias = ALIAS.read_text(encoding="utf-8")
    assert "../laclaugpt-data-collection/SKILL.md" in alias
    assert "compatibility" in alias.casefold()
    assert len(alias.splitlines()) < 40, "the alias has grown back into a duplicate skill"


@pytest.mark.parametrize("relative_path", [
    "AGENTS.md", "CODEX.md", "CLAUDE.md", "HERMES.md", "README.md",
    "docs/PHASE_BRANCHING.md", "skills/laclaugpt-data-collection/SKILL.md",
    "docs/AI26_CYBORG_ANTHROPOLOGIST.md", "docs/agents/AI26_COLLECTION_TARGETS_AGENT.md",
])
def test_active_guidance_uses_current_publication_plan(relative_path: str) -> None:
    text = (ROOT / relative_path).read_text(encoding="utf-8")
    assert "LaclauGPT_Ideological_Contestation_Over_AI.md" in text
    assert "https://github.com/TomiToivio/LaclauGPT/blob/main/docs/PUBLICATION_PLAN.md" in text
    assert "PAPER_DRAFT.md" not in text
    assert "31 December 2026" in text
    assert "TBD" in text
