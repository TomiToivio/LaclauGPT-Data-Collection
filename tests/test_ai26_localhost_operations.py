from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_ai26_collection_codebook_is_valid_yaml() -> None:
    path = ROOT / "configs/studies/ai26.collection-codebook.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["study"] == "ai26"
    assert data["version"]
    assert "existential-risk discourse" in data["formation_sampling_cues"]


def test_ai26_localhost_cron_wrappers_resolve_repo_virtualenv() -> None:
    """Cron's PATH excludes both .venv/bin and ~/.local/bin."""
    runtime = (ROOT / "scripts/ai26_runtime.sh").read_text(encoding="utf-8")
    assert ".venv/bin" in runtime
    assert ".local/bin" in runtime

    for name in (
        "run_ai26_localhost_sync.sh",
        "run_ai26_localhost_collect.sh",
        "run_ai26_localhost_media.sh",
    ):
        text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        assert "ai26_runtime.sh" in text, f"{name} does not source the runtime helper"
        assert "ai26_prepend_runtime_path" in text, f"{name} does not fix PATH"
        assert "command -v laclaugpt-" not in text, (
            f"{name} still guards on a bare `command -v laclaugpt-*`, which "
            "fails under cron"
        )


def test_ai26_localhost_collect_uses_one_wrapper_for_rss_and_phase1_plugins() -> None:
    text = (ROOT / "scripts/run_ai26_localhost_collect.sh").read_text(encoding="utf-8")
    assert "laclaugpt-server-rss" in text
    assert "laclaugpt_data_collection.ai26_localhost_collect" in text
    assert text.count("--collection-id ai26") == 2
    assert "--project-id ai26" in text
    assert "run_firefox_study.sh" not in text, "Firefox must remain interactive/manual"


def test_ai26_localhost_phase1_runner_preserves_sampling_as_provenance() -> None:
    text = (
        ROOT / "src/laclaugpt_data_collection/ai26_localhost_collect.py"
    ).read_text(encoding="utf-8")
    assert '"sampling-provenance-only"' in text
    assert '"ideology_ground_truth": False' in text
    assert '"collection_machine"' in text
    assert '"publication_time_unresolved"' in text
    assert '"bluesky"' in text
    assert '"arxiv"' in text


def test_ai26_localhost_docs_do_not_expose_personal_workstation_paths() -> None:
    text = (ROOT / "docs/AI26_LOCALHOST_COLLECTION.md").read_text(encoding="utf-8")
    lowered = text.casefold()
    assert "totoivio" not in lowered
    assert "/mnt/c/users/" not in lowered
    assert "c:\\users\\" not in lowered
    assert "<absolute-repo-path>" in text


def test_browser_docs_point_at_the_extension_that_exists() -> None:
    """Issue #50: the Firefox setup instructions must match the shipped extension.

    ``docs/BROWSER_CAPTURE.md`` described an MV3 extension under
    ``src/laclaugpt_data_collection/browser/firefox/`` and a ``/captures``
    endpoint. Neither exists: the shipped extension is the MV2 bundle in
    ``browser/firefox/`` and it posts to ``/capture``. A setup guide that points
    at a path which is not in the tree cannot be followed.
    """
    manifest = ROOT / "browser/firefox/manifest.json"
    assert manifest.is_file(), "the shipped Firefox extension moved"

    doc = (ROOT / "docs/BROWSER_CAPTURE.md").read_text(encoding="utf-8")
    assert "browser/firefox/" in doc
    assert "src/laclaugpt_data_collection/browser/firefox" not in doc
    assert "/captures" not in doc, "the backend has no /captures endpoint"
    assert "127.0.0.1:8765/capture" in doc
    # The health check is POST-only; a documented GET would fail.
    assert "-X POST http://127.0.0.1:8765/ping" in doc


def test_firefox_readme_documents_the_real_backend_command() -> None:
    """``--database`` was never a capture-server flag; it requires study config + data root."""
    readme = (ROOT / "browser/firefox/README.md").read_text(encoding="utf-8")
    assert "--database" not in readme
    assert "--study-config" in readme
    assert "--data-root" in readme
    assert "-X POST http://127.0.0.1:8765/ping" in readme

