"""NooPunk opt-in settings use existing study/discovery loaders."""
from datetime import date
from pathlib import Path

from laclaugpt_data_collection.study import load_config
from laclaugpt_data_collection.study_discovery import load_discovery_config

CONFIG = Path(__file__).resolve().parents[1] / "configs/studies"


def test_fi27_collection_has_no_election_cutoff():
    study = load_config(CONFIG / "fi27.example.yaml")
    assert study.study == "fi27"
    assert study.in_window(date(2028, 1, 1))
    assert {"tiktok", "instagram", "x"} <= set(study.platforms)


def test_noopunk_explicit_opt_in_enables_both_studies():
    config = load_discovery_config(CONFIG / "noopunk.discovery.example.yaml")
    assert config.source_for("ai26", "x") is not None
    for source in ("tiktok", "instagram", "x", "rss", "api"):
        assert config.source_for("fi27", source) is not None
    default = load_discovery_config(CONFIG / "discovery.example.yaml")
    assert default.source_for("fi27", "parliament") is None
