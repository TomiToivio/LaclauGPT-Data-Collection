"""Offline checks for post identity and incomplete page captures."""

from unittest.mock import Mock

import pytest

from collection.tiktok.database import mark_downloaded, mark_processing
from collection.tiktok.diagnosis import _scope


@pytest.mark.parametrize("value", [None, {}, [], "  "])
def test_state_updates_validate_identity_before_accessing_storage(value: object) -> None:
    with pytest.raises(ValueError, match="source_url"):
        mark_processing(Mock(), value, now="now")
    with pytest.raises(ValueError, match="source_url"):
        mark_downloaded(Mock(), value, allas_uri="synthetic", now="now")


def test_incomplete_capture_has_no_scope() -> None:
    opening = '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">'
    assert _scope(opening * 1000) == {}
    assert _scope(opening + "null</script>") == {}
    assert _scope(opening + '{"__DEFAULT_SCOPE__":{"item":1}}</script>') == {"item": 1}
