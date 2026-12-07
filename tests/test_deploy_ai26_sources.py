"""Synthetic tests for the explicit AI26 manifest deployment gate."""
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy_ai26_sources.py"


def invoke(tmp_path, tracked, deployed, *flags):
    target = tmp_path / "tracked.toml"
    current = tmp_path / "deployed.toml"
    target.write_text(tracked, encoding="utf-8")
    if deployed is not None:
        current.write_text(deployed, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--tracked", str(target),
         "--deployed", str(current), *flags],
        capture_output=True, text=True, check=False,
    )
    return result, current


def test_default_dry_run_does_not_mutate(tmp_path):
    old = '[[feed]]\nname="old"\nfeed_url="https://old.example/rss"\n'
    new = '[[feed]]\nname="new"\nfeed_url="https://new.example/rss"\n'
    result, current = invoke(tmp_path, new, old)
    assert result.returncode == 0
    assert "DRY RUN ONLY" in result.stdout
    assert current.read_text() == old


def test_removal_requires_explicit_acknowledgement(tmp_path):
    old = '[[feed]]\nname="old"\nfeed_url="https://old.example/rss"\n'
    new = '[[feed]]\nname="new"\nfeed_url="https://new.example/rss"\n'
    result, current = invoke(tmp_path, new, old, "--apply")
    assert result.returncode == 2
    assert current.read_text() == old
    result, current = invoke(tmp_path, new, old, "--apply", "--allow-removals")
    assert result.returncode == 0
    assert current.read_text() == new
    assert list(tmp_path.glob("deployed.toml.backup-*"))


def test_addition_apply_and_idempotence(tmp_path):
    old = '[[feed]]\nname="old"\nfeed_url="https://old.example/rss"\n'
    new = old + '[[feed]]\nname="new"\nfeed_url="https://new.example/rss"\n'
    result, current = invoke(tmp_path, new, old, "--apply")
    assert result.returncode == 0
    assert current.read_text() == new
    result, current = invoke(tmp_path, new, new, "--apply")
    assert result.returncode == 0
    assert "Already synchronized" in result.stdout


def test_a_kind_change_is_reported_as_a_removal_and_needs_acknowledgement(tmp_path):
    """The real 2026-10-09 case: `openai_news` moved web_source -> feed.

    The identity key includes the kind, so moving a source from the blocked HTML
    page to its official RSS feed (#170) reads as one removal + one addition even
    though the source is preserved. The gate must still refuse the silent drop
    until a human acknowledges it, because the helper cannot know a removal is a
    kind change from the manifests alone.
    """
    deployed = (
        '[[web_source]]\nname = "openai_news"\nurl = "https://openai.com/news"\n'
    )
    tracked = (
        '[[feed]]\nname = "openai_news"\nfeed_url = "https://openai.com/news/rss.xml"\n'
    )
    result, current = invoke(tmp_path, tracked, deployed, "--apply")
    assert result.returncode == 2, "a kind change must not deploy silently"
    assert "removed active sources: 1" in result.stdout
    assert current.read_text() == deployed
    result, current = invoke(tmp_path, tracked, deployed, "--apply", "--allow-removals")
    assert result.returncode == 0
    assert current.read_text() == tracked


def test_symlinked_manifest_is_refused(tmp_path):
    """A symlinked runtime manifest can point anywhere; the gate must refuse it."""
    real = tmp_path / "real.toml"
    real.write_text('[[feed]]\nname="x"\nfeed_url="https://x.example/rss"\n', encoding="utf-8")
    target = tmp_path / "tracked.toml"
    target.write_text('[[feed]]\nname="y"\nfeed_url="https://y.example/rss"\n', encoding="utf-8")
    link = tmp_path / "link.toml"
    link.symlink_to(real)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--tracked", str(target), "--deployed", str(link), "--apply"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert "symlink" in (result.stdout + result.stderr).lower()

def audited_rows():
    return "\n".join(
        f'[[feed]]\nname = "{name}"\nfeed_url = "https://example.org/{name}"\nnews_profile = "test"\n'
        for name in ("yle_ai", "svenska_yle_ai", "hs_ai", "iltalehti_ai", "ilta_sanomat_ai")
    ) + '\n[[web_source]]\nname = "eduskunta_ai_speeches"\ncollector = "eduskunta"\nquery = "tekoäly"\n'


def test_additive_preserves_private_rows_and_settings(tmp_path):
    old = 'private_setting = "private-example"\n[[mastodon_account]]\nhandle = "private-handle"\n'
    tracked = audited_rows() + '\n[[feed]]\nname = "unrelated"\nfeed_url = "https://other.example"\n'
    result, current = invoke(tmp_path, tracked, old, "--add-audited-finnish-only")
    assert result.returncode == 0
    assert "private-example" not in result.stdout
    assert "private-handle" not in result.stdout
    assert current.read_text() == old
    result, current = invoke(tmp_path, tracked, old, "--add-audited-finnish-only", "--apply")
    assert result.returncode == 0, result.stderr
    merged = current.read_text()
    assert merged.startswith(old)
    assert "unrelated" not in merged
    assert "audited Finnish rows to append: 6" in result.stdout
    assert list(tmp_path.glob("deployed.toml.backup-*"))
    result, current = invoke(tmp_path, tracked, merged, "--add-audited-finnish-only", "--apply")
    assert result.returncode == 0
    assert current.read_text() == merged
    assert "Already synchronized" in result.stdout


def test_additive_conflict_refused(tmp_path):
    old = '[[feed]]\nname = "yle_ai"\nfeed_url = "https://example.org/different"\n'
    result, current = invoke(tmp_path, audited_rows(), old, "--add-audited-finnish-only", "--apply")
    assert result.returncode == 2
    assert current.read_text() == old


def test_additive_missing_audited_rows_refused(tmp_path):
    old = '[[mastodon_account]]\nhandle = "private-handle"\n'
    result, current = invoke(tmp_path, audited_rows().replace("svenska_yle_ai", "other"),
                             old, "--add-audited-finnish-only", "--apply")
    assert result.returncode == 2
    assert current.read_text() == old
