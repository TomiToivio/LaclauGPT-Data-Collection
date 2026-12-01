"""The README's source map must match the code (#575).

A map that is written once and never checked is a map that lies after the first refactor. These
tests make the map a contract: CI fails when a collector is added, renamed or removed without the
README following, and when a directory-guide row points at a file that no longer exists.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"


def load_tool():
    """Import ``tools/source_map.py`` as a module (it is a script, not part of the package)."""
    path = REPO_ROOT / "tools" / "source_map.py"
    spec = importlib.util.spec_from_file_location("source_map", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["source_map"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def source_map():
    return load_tool()


def test_the_readme_block_is_current(source_map):
    readme = README.read_text(encoding="utf-8")

    assert source_map.BEGIN in readme and source_map.END in readme
    current = readme[
        readme.index(source_map.BEGIN) : readme.index(source_map.END) + len(source_map.END)
    ]
    assert current.strip() == source_map.render().strip(), (
        "README source map is stale; run `python tools/source_map.py`"
    )


def test_every_collector_module_is_classified(source_map):
    """A new collector cannot arrive without a decision about what kind of thing it is."""
    paths = sorted(source_map.COLLECTORS.glob("*.py"))
    paths += sorted((source_map.COLLECTORS / "platforms").glob("*.py"))
    keys = {
        path.stem if path.parent == source_map.COLLECTORS else f"platforms/{path.stem}"
        for path in paths
        if path.name != "__init__.py"
    }

    assert keys, "no collector modules found; the scan is broken"
    assert keys == set(source_map.CATEGORIES), (
        f"unclassified: {sorted(keys - set(source_map.CATEGORIES))}; "
        f"stale classifications: {sorted(set(source_map.CATEGORIES) - keys)}"
    )


def test_the_directory_guide_only_names_files_that_exist(source_map):
    for _title, _description, modules in source_map.DIRECTORY:
        for module in modules:
            path = source_map.PACKAGE / f"{module}.py"
            assert path.exists(), f"directory guide names {module}.py, which does not exist"


def test_every_package_module_appears_somewhere_in_the_guide(source_map):
    """Otherwise a researcher browsing the guide never learns a file exists."""
    listed = {
        module for _title, _description, modules in source_map.DIRECTORY for module in modules
    }
    present = {
        path.stem for path in source_map.PACKAGE.glob("*.py") if path.name not in {"__init__.py"}
    }
    # Collectors have their own map below; the guide covers the root package.
    missing = sorted(present - listed)
    assert not missing, f"root modules missing from the directory guide: {missing}"


def test_the_source_map_names_the_real_callers(source_map):
    """A spot check: the Eduskunta adapter is called by the Laskin runner, not by nothing."""
    importers = source_map._importers("eduskunta")

    assert any(path.endswith("ai26_laskin_runner.py") for path in importers)


def test_the_two_eduskunta_modules_are_not_confused(source_map):
    """The package has both ``eduskunta`` and ``collectors.eduskunta``; the map must not merge them."""
    top_level = source_map._importers("eduskunta")

    assert "src/laclaugpt_data_collection/collectors/eduskunta.py" not in top_level
    assert not any(path.endswith("collectors/eduskunta.py") for path in top_level)


def test_the_map_is_markdown_with_links(source_map):
    block = source_map.render()

    for fragment in (
        "### Directory guide",
        "### Source-to-collector map",
        "](src/laclaugpt_data_collection/",
    ):
        assert fragment in block
