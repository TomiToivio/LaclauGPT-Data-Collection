# -*- coding: utf-8 -*-
"""Read-only corpus audit for the AI26 store: coverage and concentration (#207/#208/#215).

Three open issues measure the same store from different angles and each needed a
one-off script to reproduce:

- **#215** -- 3 sources are ~50% of the store and the whole Bluesky stratum is two
  individuals' timelines.
- **#208** -- the grassroots arena is 1.9% of the corpus, Finnish-language
  evidence is 4 unusable records, and 4 of 7 declared platforms produce nothing.
- **#207** -- the X stratum is nominal: 55 records from one 2026-09-16 run, none
  from a configured handle, arena empty, 12 below the publication floor.

Each is a **sampling** finding whose resolution belongs to the author. What this
tool adds is the part that does not: making all three **measurable in one pass,
deterministically**, so the decision is a reading rather than a re-investigation.

Design rules, so a number from here can be trusted:

- **Read-only.** It takes records in memory and returns a dict; it never opens a
  store, writes a file, or contacts a service. The caller supplies the records.
- **Nothing is inferred.** Every bucket has an explicit `unknown` / blank bucket,
  because a share computed over a silently dropped remainder is how a coverage
  gap hides. If 64% of records carry no language, the report says so.
- **No thresholds.** The tool does not decide what "too concentrated" means; it
  reports counts and shares. The one derived fact it states is a plain
  dominance count (`top_n_share`), not a verdict.
- **Denominators are named.** Every ratio is reported with the denominator it
  used, so "1.9% of the corpus" cannot silently change meaning between runs.
"""
from __future__ import annotations

from collections import Counter
from typing import Any
from collections.abc import Iterable

#: The arenas the paper declares, in a stable reporting order. A record whose
#: arena is none of these is reported under "unknown" rather than dropped.
KNOWN_ARENAS: tuple[str, ...] = ("elites", "grassroots", "parliamentary")

#: Platforms the study config declares, for the declared-but-empty check (#208).
DECLARED_PLATFORMS: tuple[str, ...] = (
    "rss",
    "web",
    "x",
    "arxiv",
    "bluesky",
    "mastodon",
    "youtube",
    "tiktok",
    "instagram",
)

_UNKNOWN = "unknown"
_BLANK = "(blank)"


def _source_field(record: dict[str, Any], *paths: tuple[str, ...]) -> str:
    """Read the first present, non-empty value from a list of nested paths."""
    for path in paths:
        node: Any = record
        for key in path:
            if not isinstance(node, dict):
                node = None
                break
            node = node.get(key)
        if isinstance(node, str) and node.strip():
            return node.strip()
    return ""


def record_arena(record: dict[str, Any]) -> str:
    """Arena, from the top level or portable metadata. '' when absent."""
    value = _source_field(
        record,
        ("arena",),
        ("source", "raw_metadata", "arena"),
        ("provenance",),
    )
    if value:
        return value
    # provenance is a list; check its last entry's metadata
    provenance = record.get("provenance")
    if isinstance(provenance, list) and provenance and isinstance(provenance[-1], dict):
        metadata = provenance[-1].get("metadata") or {}
        if isinstance(metadata, dict):
            arena = metadata.get("arena")
            if isinstance(arena, str) and arena.strip():
                return arena.strip()
    return ""


def record_platform(record: dict[str, Any]) -> str:
    return _source_field(record, ("platform",), ("source", "platform"))


def record_source_name(record: dict[str, Any]) -> str:
    return _source_field(
        record,
        ("source_name",),
        ("source", "raw_metadata", "source_name"),
        ("source", "name"),
    )


def record_author(record: dict[str, Any]) -> str:
    return _source_field(
        record,
        ("author",),
        ("source", "author"),
        ("source", "raw_metadata", "actor_name"),
    )


def record_language(record: dict[str, Any]) -> str:
    return _source_field(record, ("language",), ("source", "language"), ("content", "language"))


def record_publication(record: dict[str, Any]) -> str:
    return _source_field(
        record,
        ("published_at",),
        ("source", "created_at"),
        ("content", "published_at"),
        # The collection layer's normalised publication time, and the field the study's window
        # query filters on (meta #88). Without it a record whose only timestamp is the handoff one
        # reads as undated, which turns a dated record into an unexplained exclusion.
        ("handoff", "published_at"),
    )


def _shares(counter: Counter[str], total: int) -> list[dict[str, Any]]:
    """Ranked counts with share-of-total, biggest first, ties by name."""
    return [
        {"name": name, "count": count, "share": (count / total) if total else 0.0}
        for name, count in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _normalise_declared(value: str) -> str:
    """Compare a declared source name or handle with a captured author handle.

    Captures record ``@MIRIBerkeley`` or ``miriberkeley`` depending on what the page rendered, and a
    study config may write either form as a source name. Case and a leading ``@`` are therefore not
    meaningful differences.
    """
    return str(value or "").strip().lstrip("@").casefold()


def audit_records(
    records: Iterable[dict[str, Any]],
    *,
    top_n: int = 3,
    publication_floor: str = "",
    configured_sources: Iterable[str] | None = None,
    deferred_platforms: Iterable[str] | None = None,
    arena_languages: dict[str, Iterable[str]] | None = None,
) -> dict[str, Any]:
    """Summarise coverage and concentration over canonical records.

    Parameters
    ----------
    records:
        Canonical record dicts (as persisted). Nothing is mutated.
    top_n:
        The dominance window reported as `top_n_share` (#215 uses 3).
    publication_floor:
        ISO date string; records published before it are counted as
        `off_floor` (#207/#208 need this).
    configured_sources:
        Source names/handles the manifest declares, for the
        "configured but unrepresented" check (#207's core finding).
    deferred_platforms:
        Platforms the current collection STAGE cannot reach (issue #207). A
        declared platform that is deferred and empty is reported as `deferred`,
        never as an unexplained coverage failure: on a browser-free stage the X
        stratum cannot be collected, so counting it as "should have data" would
        be a false alarm. Omitting the parameter keeps the previous behaviour and
        is reported as `checked: False`, so an unrun distinction cannot read as
        an all-clear.

    Returns a JSON-serialisable report. Every share names its denominator.
    """
    materialized = [r for r in records if isinstance(r, dict)]
    total = len(materialized)

    arena_counts: Counter[str] = Counter(record_arena(r) or _BLANK for r in materialized)
    platform_counts: Counter[str] = Counter(record_platform(r) or _BLANK for r in materialized)
    language_counts: Counter[str] = Counter(record_language(r) or _BLANK for r in materialized)
    source_counts: Counter[str] = Counter(record_source_name(r) or _BLANK for r in materialized)
    author_counts: Counter[str] = Counter(record_author(r) or _BLANK for r in materialized)

    # Bluesky specifically: #215 found the whole stratum is two individuals'
    # timelines, so it needs its own author concentration, not the global one.
    platform_author_counts: dict[str, list[dict[str, Any]]] = {}
    for platform in sorted({record_platform(r) or _BLANK for r in materialized}):
        subset = [r for r in materialized if (record_platform(r) or _BLANK) == platform]
        platform_author_counts[platform] = _shares(
            Counter(record_author(r) or _BLANK for r in subset), len(subset)
        )

    ranked_sources = _shares(source_counts, total)
    top_n_share = sum(entry["count"] for entry in ranked_sources[:top_n]) / total if total else 0.0

    off_floor = 0
    if publication_floor:
        for record in materialized:
            published = record_publication(record)
            if published and published[:10] < publication_floor[:10]:
                off_floor += 1

    configured = [c.strip() for c in (configured_sources or []) if isinstance(c, str) and c.strip()]
    represented = {record_source_name(r) for r in materialized}
    represented |= {record_author(r) for r in materialized}
    unrepresented = sorted(c for c in configured if c not in represented)
    # "checked, none missing" and "never checked" are DIFFERENT facts, and a summary
    # that reports both as `0 unrepresented` hides the difference: a reader sees
    # "0 configured source(s) unrepresented" and concludes the X-stratum check
    # passed, when `--configured-sources` was omitted and nothing was compared at
    # all. #207's core finding is exactly a nominal stratum, so this tool must not
    # be able to fake its own all-clear. `checked` makes the state explicit.
    configured_checked = bool(configured)

    # The opposite failure to `unrepresented`, and the one that hides itself (#470).
    #
    # `unrepresented` asks "is every declared source present?". It cannot notice the
    # inverse: a handle that feeds the corpus while appearing in no group of the study
    # config. Those records arrive with a blank arena and no platform, so they are not
    # a collection bug and not a missing source -- they are an *undeclared stratum*, and
    # an audit that only checks one direction reports a clean, fully declared plan while
    # they accumulate. In AI26 that was 609 records (4.9 % of the corpus) from eleven
    # elite X handles that no config named.
    #
    # This is reported, never resolved: whether such a handle should be declared in
    # `groups:` or recorded as an explicit out-of-plan `exploratory` block is a sampling
    # decision for the researcher, not something an audit may decide (paper §4.2: a
    # record without an evidenced arena is counted separately, not assigned silently).
    # Only checked when the caller passed a declared list, so an unrun check cannot read
    # as an all-clear.
    declared_lookup = {_normalise_declared(c) for c in configured}
    undeclared_authors = sorted(
        name
        for name in author_counts
        if name and name != _BLANK and _normalise_declared(name) not in declared_lookup
    )
    undeclared_record_count = sum(author_counts[name] for name in undeclared_authors)

    deferred = sorted({p.strip() for p in (deferred_platforms or []) if isinstance(p, str) and p.strip()})
    declared_empty_all = [p for p in DECLARED_PLATFORMS if platform_counts.get(p, 0) == 0]
    empty_deferred = [p for p in declared_empty_all if p in deferred]
    # A platform that is deferred AND has records is a contradiction worth naming:
    # the stage reachability declaration is then stale, not the data.
    deferred_with_records = [p for p in deferred if platform_counts.get(p, 0) > 0]

    arena_shares = {
        arena: (arena_counts.get(arena, 0) / total if total else 0.0)
        for arena in KNOWN_ARENAS
    }

    # #294: a language-stratified arena cannot be reported on when none of its
    # records carry a language, and a store-wide "N without language" total hides
    # exactly that: the empty arena is diluted by arenas that do label. So the
    # cross-tab is per arena, and when the study declares an arena's language scope
    # the report says how many records actually fall inside it. `checked: False`
    # keeps "no scope passed" from reading as an all-clear.
    declared_scope: dict[str, list[str]] = {
        arena: [str(tag).strip().lower() for tag in tags if str(tag).strip()]
        for arena, tags in (arena_languages or {}).items()
        if isinstance(tags, Iterable) and not isinstance(tags, str)
    }
    arena_language: dict[str, dict[str, Any]] = {}
    for arena in sorted(arena_counts):
        subset = [r for r in materialized if (record_arena(r) or _BLANK) == arena]
        counts = Counter(record_language(r) or _BLANK for r in subset)
        declared = declared_scope.get(arena, [])
        labelled = sum(
            count
            for language, count in counts.items()
            if language not in (_BLANK, _UNKNOWN)
        )
        arena_language[arena] = {
            "records": len(subset),
            "counts": dict(sorted(counts.items())),
            "labelled": labelled,
            "unlabelled": counts.get(_BLANK, 0) + counts.get(_UNKNOWN, 0),
            "declared_languages": declared,
            "declared_scope_checked": bool(declared),
            "records_in_declared_scope": (
                sum(count for language, count in counts.items() if language in declared)
                if declared
                else None
            ),
        }

    return {
        "total": total,
        "denominator": {
            "records": total,
            "note": "every share below is count/records; blank and unknown are kept as buckets",
        },
        "by_arena": {
            "counts": {k: v for k, v in arena_counts.items()},
            "shares": arena_shares,
            "unknown": arena_counts.get(_BLANK, 0) + arena_counts.get(_UNKNOWN, 0),
        },
        "by_platform": {
            "counts": {k: v for k, v in platform_counts.items()},
            "declared": list(DECLARED_PLATFORMS),
            "declared_but_empty": declared_empty_all,
            # Issue #207: an empty platform the current stage cannot reach is
            # DEFERRED, not a failed collection. Reporting them together made the
            # nominal X stratum look like a coverage problem to fix on Laskin.
            "deferred": deferred,
            "empty_and_deferred": empty_deferred,
            "empty_and_expected": [p for p in declared_empty_all if p not in deferred],
            "deferred_check_ran": bool(deferred),
            "deferred_but_has_records": deferred_with_records,
        },
        "by_language": {
            "counts": {k: v for k, v in language_counts.items()},
            "unlabelled": language_counts.get(_BLANK, 0),
        },
        "by_arena_language": {
            "arenas": arena_language,
            "declared_scope_checked": bool(declared_scope),
            "note": (
                "per-arena language cross-tab; a stratified arena with 0 labelled "
                "records cannot demonstrate the stratification the study promises"
            ),
        },
        "by_source": {"ranked": ranked_sources},
        "by_author": {
            "ranked": _shares(author_counts, total),
            "per_platform": platform_author_counts,
        },
        "concentration": {
            "top_n": top_n,
            "top_n_share": top_n_share,
            "top_n_names": [entry["name"] for entry in ranked_sources[:top_n]],
            "denominator": total,
        },
        "publication_floor": {
            "floor": publication_floor,
            "off_floor": off_floor,
        },
        "configured_sources": {
            "configured": len(configured),
            "checked": configured_checked,
            "unrepresented": unrepresented,
            "unrepresented_count": len(unrepresented),
            # The inverse check (#470): authors with records that no declared source names.
            "undeclared_checked": configured_checked,
            "undeclared_count": len(undeclared_authors) if configured_checked else None,
            "undeclared": undeclared_authors if configured_checked else [],
            "undeclared_records": undeclared_record_count if configured_checked else None,
        },
    }


def audit_summary(report: dict[str, Any]) -> str:
    """One-line summary for a log line or issue comment.

    The configured-source clause must distinguish "checked, none missing" from
    "not checked": reporting both as `0 ... unrepresented` is how #207's nominal
    stratum would read as an all-clear.
    """
    configured = report["configured_sources"]
    if configured.get("checked"):
        configured_clause = (
            f"{configured['unrepresented_count']} of {configured['configured']} "
            "configured source(s) unrepresented"
        )
    else:
        configured_clause = "configured-source check not run (pass --configured-sources)"
    # #470: an undeclared stratum is invisible in the "unrepresented" clause, so it gets its own.
    if configured.get("undeclared_checked"):
        configured_clause += (
            f", {configured['undeclared_count']} undeclared author(s) contributing "
            f"{configured['undeclared_records']} record(s)"
        )
    # #294: name an arena whose whole stratum carries no language, rather than
    # folding it into a store-wide total diluted by labelled arenas.
    silent_arenas = [
        arena
        for arena, entry in (report.get("by_arena_language") or {}).get("arenas", {}).items()
        if entry.get("declared_scope_checked") and entry.get("labelled") == 0 and entry.get("records")
    ]
    language_clause = f"{report['by_language']['unlabelled']} without language"
    if silent_arenas:
        language_clause += (
            f" ({', '.join(sorted(silent_arenas))} arena has 0 labelled records)"
        )
    return (
        # Issue #353: lead with the truncation, not with the numbers. A summary that
        # states a share without stating its denominator is the failure this guards.
        (
            f"TRUNCATED: auditing {report['records_scanned']} of "
            f"{report['records_available']} records (--limit {report['limit']}); "
            "all shares below are shares of that SAMPLE, not of the corpus | "
            if report.get("truncated")
            else ""
        )
        + f"corpus audit: {report['total']} records | "
        f"grassroots {report['by_arena']['shares'].get('grassroots', 0.0):.1%}, "
        f"unknown-arena {report['by_arena']['unknown']} | "
        f"top-{report['concentration']['top_n']} share "
        f"{report['concentration']['top_n_share']:.1%} | "
        f"{language_clause} | "
        f"{configured_clause} | "
        + (
            f"{len(report['by_platform']['empty_and_expected'])} declared platform(s) empty "
            f"({len(report['by_platform']['empty_and_deferred'])} deferred by stage)"
            if report["by_platform"].get("deferred_check_ran")
            else f"{len(report['by_platform']['declared_but_empty'])} declared platform(s) empty "
            "(stage-reachability check not run)"
        )
    )
