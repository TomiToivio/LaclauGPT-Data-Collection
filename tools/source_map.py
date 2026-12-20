"""Generate and check the README's source-to-collector map and directory guide (#575).

The map is generated rather than hand-written because a hand-written map goes stale silently, and a
stale map is worse than none: a researcher who follows it lands in a module that no longer does the
work. `python tools/source_map.py` rewrites the block between the markers; `--check` fails when the
README disagrees with the code, which is what CI runs.

Every module in ``collectors/`` must be classified here. An unclassified module fails the check, so
adding a collector forces a decision about where it belongs rather than letting it drift.
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = REPO_ROOT / "src" / "laclaugpt_data_collection"
COLLECTORS = PACKAGE / "collectors"
README = REPO_ROOT / "README.md"

BEGIN = "<!-- source-map:begin -->"
END = "<!-- source-map:end -->"

#: Which collectors are sources, which are shared machinery. Every module in ``collectors/`` and
#: ``collectors/platforms/`` must appear exactly once.
CATEGORIES: dict[str, str] = {
    # One module per external source family.
    "aiid": "Source adapter",
    "arxiv": "Source adapter",
    "bluesky": "Source adapter",
    "eduskunta": "Source adapter",
    "mastodon": "Source adapter",
    "news": "Source adapter",
    "news_fi_sv": "Source adapter",
    "openalex": "Source adapter",
    "podcast": "Source adapter",
    "rss": "Source adapter",
    "telegram": "Source adapter",
    "threads": "Source adapter",
    "x_apify": "Source adapter",
    "youtube": "Source adapter",
    "platforms/instagram": "Source adapter (capture parser)",
    "platforms/tiktok": "Source adapter (capture parser)",
    "platforms/twitter": "Source adapter (capture parser)",
    "platforms/tiktok_extras": "Source adapter (capture parser)",
    # Shared machinery.
    "base": "Shared: collector protocol",
    "ingest": "Shared: captured-response ingestion",
    "documents": "Shared: document/PDF extraction",
    "minet_backend": "Shared: optional fetch backend",
    "news_sources": "Shared: news source table",
    "spool": "Shared: offline directory spool",
    "platforms/common": "Shared: parser helpers",
}

#: The directory guide. Each group names the modules that belong to it; a module may appear in more
#: than one group only when that is genuinely useful to a reader (``models`` and ``canonical``).
DIRECTORY: list[tuple[str, str, list[str]]] = [
    (
        "Runners and schedules (start here to see what actually runs)",
        "Each entry point is a bounded run with its own host assumptions; none of them is a library.",
        [
            "ai26_laskin_runner",
            "ai26_localhost_collect",
            "ai26_browser",
            "server_runner",
            "fi27_eduskunta_cycle",
            "brazil26_browser",
            "brazil26_localhost_collect",
            "agents/daily_run",
            "media_runner",
            "distributed_media_runner",
            "handoff_runner",
            "field_report_cli",
            "cli",
        ],
    ),
    (
        "Configuration and studies",
        "Configuration is layered (env → private dir → manifest). Studies are versioned data, not code forks.",
        [
            "config",
            "effective_config",
            "study",
            "study_discovery",
            "background_knowledge",
            "entity_match",
            "codebook_scope",
            "unified_tags",
            "profiles",
            "config_cli",
            "redis_config_cli",
        ],
    ),
    (
        "Access control for remote capture",
        "A remote browser is authenticated on every request: scoped, short-lived, revocable tokens plus a membership check, never a shared key in the add-on.",
        [
            "de_access",
        ],
    ),
    (
        "Records, normalization and the analysis handoff",
        "The canonical record is the only thing Analysis sees; everything here protects that contract.",
        [
            "models",
            "url_registry",
            "promotion",
            "canonical",
            "normalize",
            "source_record_compat",
            "interchange",
            "handoff",
            "analysis_schema_compat",
            "source_record_compat",
            "language",
            "attribution",
            "source_identity",
            "field_reports",
            "ethnography_session",
        ],
    ),
    (
        "Storage, queue and distributed state",
        "Local or distributed backends behind one interface; jobs are leased, not fired and forgotten.",
        [
            "store",
            "queue_expiry",
            "factory",
            "distributed",
            "distributed_jobs",
            "distributed_capture",
            "distributed_sync",
            "media_state",
            "redis_control",
            "realtime",
            "messaging",
        ],
    ),
    (
        "Media and raw captures",
        "Media is fetched, archived and replayed; it is never interpreted here.",
        [
            "media",
            "immediate_media",
            "ai26_attachment_archive",
            "raw_replay",
            "capture",
            "capture_server",
            "multi_capture_server",
            "browser",
            "browser_fetch",
            "publisher_capture",
            "web_fetch",
            "web_discovery",
        ],
    ),
    (
        "Verification and auditing",
        "Read-only checks: they exist to make a quiet failure loud.",
        [
            "ai26_verification",
            "corpus_audit",
            "duplicate_audit",
            "manifest_drift",
            "evaluation_frame",
            "ai26_local_reconcile",
            "arena_backfill",
            "ai26_arena_coverage",
        ],
    ),
    (
        "Domain support",
        "Source-family rules that are decisions about the research, not plumbing.",
        [
            "collectors/aiid",
            "eduskunta",
            "collectors/eduskunta",
            "collectors/news_fi_sv",
            "source_allowlist",
            "source_budget",
            "ai26_source_frame",
            "rss_body_enrichment",
        ],
    ),
    (
        "Compatibility and optional integrations",
        "Kept deliberately thin: read a legacy shape, convert it, stop.",
        [
            "source_record_compat",
            "acdt_compat",
            "phase0_mongo",
            "plugins",
            "kg",
            "rag",
            "deployment",
        ],
    ),
]


def _module_doc(path: pathlib.Path) -> str:
    """The first line of the module docstring, which is what a reader needs in a table."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError:
        return "(module does not parse)"
    lines = (ast.get_docstring(tree) or "").strip().splitlines()
    return lines[0].strip() if lines else "(no docstring)"


def _public_entries(path: pathlib.Path) -> str:
    """The names a reader would import: classes and functions that do not start with an underscore."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError:
        return ""
    names = [
        node.name
        for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
    ]
    # Constants like PARTIES are part of the interface too, but a table of ten names is unreadable.
    return ", ".join(f"`{name}`" for name in names[:3])


def _module_name_of(path: pathlib.Path) -> str:
    """The dotted module name of a file inside ``src/``, or an empty string outside it."""
    try:
        relative = path.resolve().relative_to((REPO_ROOT / "src").resolve())
    except ValueError:
        return ""
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imported_modules(path: pathlib.Path) -> set[str]:
    """Every module this file imports, with relative imports resolved against its own package.

    Resolution is done properly rather than by grepping the module name: the package has both
    ``laclaugpt_data_collection.eduskunta`` and ``...collectors.eduskunta``, so a textual match
    would attribute one module's callers to the other.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except (SyntaxError, OSError):
        return set()

    own = _module_name_of(path)
    package = own.rsplit(".", 1)[0] if own else ""
    found: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                # level 1 is this module's own package; each extra level goes up one more.
                trimmed = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                prefix = ".".join(trimmed)
                full = f"{prefix}.{module}" if prefix and module else (module or prefix)
            else:
                full = module
            if full:
                found.add(full)
            for alias in node.names:
                if alias.name != "*":
                    found.add(f"{full}.{alias.name}" if full else alias.name)

    return found


def _importers(target: str) -> list[str]:
    """Files that import this collector, as relative paths — the map's call-site column."""
    full = "laclaugpt_data_collection.collectors." + target.replace("/", ".")
    found: list[str] = []
    search_roots = [REPO_ROOT / "src", REPO_ROOT / "scripts", REPO_ROOT / "tests"]
    for path in [item for root in search_roots for item in sorted(root.rglob("*.py"))]:
        if _module_name_of(path) == full:
            continue
        if full in _imported_modules(path):
            found.append(str(path.relative_to(REPO_ROOT)))

    # Production call sites first; a test is useful evidence but not the place a run begins.
    def rank(item: str) -> tuple[int, str]:
        return (0 if item.startswith("src/") else 1 if item.startswith("scripts/") else 2, item)

    return sorted(found, key=rank)


def _collector_rows() -> list[str]:
    rows: list[str] = []
    paths = sorted(COLLECTORS.glob("*.py")) + sorted((COLLECTORS / "platforms").glob("*.py"))
    for path in paths:
        if path.name == "__init__.py":
            continue
        key = path.stem if path.parent == COLLECTORS else f"platforms/{path.stem}"
        category = CATEGORIES.get(key)
        if category is None:
            raise SystemExit(
                f"{key} is not classified in tools/source_map.py; classify it before merging"
            )
        link = path.relative_to(REPO_ROOT).as_posix()
        importers = _importers(key)
        called_by = ", ".join(f"`{item}`" for item in importers[:3]) or "—"
        rows.append(
            f"| [{path.stem}.py]({link}) | {category} | {_module_doc(path)} | {called_by} |"
        )
    return rows


def _directory_rows() -> list[str]:
    rows: list[str] = []
    for title, description, modules in DIRECTORY:
        for module in modules:
            path = PACKAGE / f"{module}.py"
            if not path.exists():
                raise SystemExit(f"directory guide names {module}.py, which does not exist")
        # The link text keeps the directory when there is one: the package has both
        # ``eduskunta.py`` and ``collectors/eduskunta.py``, and they are different things.
        links = ", ".join(
            f"[{module}.py](src/laclaugpt_data_collection/{module}.py)" for module in modules
        )
        rows.append(f"| **{title}** | {description} | {links} |")
    return rows


def render() -> str:
    """The whole block, in the order a researcher reads it: what runs, then where each source lives."""
    lines = [
        BEGIN,
        "",
        "## Where the code lives",
        "",
        "Generated by `python tools/source_map.py` and checked in CI; if the table disagrees with the",
        "code, `python tools/source_map.py --check` fails. Every module in `collectors/` must be",
        "classified, so a new source cannot arrive without saying what it is.",
        "",
        "### Directory guide",
        "",
        "| Group | What it is for | Modules |",
        "| --- | --- | --- |",
        *_directory_rows(),
        "",
        "### Source-to-collector map",
        "",
        "| Collector | Kind | What it does | Imported by |",
        "| --- | --- | --- | --- |",
        *_collector_rows(),
        "",
        "A source adapter fetches and normalizes; a capture parser turns a stored browser response into",
        "records. Neither decides what a record *means*: relevance is Analysis Step 0's job, per study.",
        "",
        END,
    ]
    return "\n".join(lines)


def _replace_block(readme: str, block: str) -> str:
    if BEGIN not in readme or END not in readme:
        raise SystemExit(f"README.md is missing the {BEGIN} / {END} markers")
    before = readme[: readme.index(BEGIN)]
    after = readme[readme.index(END) + len(END) :]
    return before + block + after


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="fail if README disagrees with the code"
    )
    args = parser.parse_args(argv)

    block = render()
    readme = README.read_text(encoding="utf-8")
    if args.check:
        current = (
            readme[readme.index(BEGIN) : readme.index(END) + len(END)] if BEGIN in readme else ""
        )
        if current.strip() != block.strip():
            print("README source map is stale; run `python tools/source_map.py`", file=sys.stderr)
            return 1
        print("source map matches the code")
        return 0

    README.write_text(_replace_block(readme, block), encoding="utf-8")
    print("README source map regenerated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
