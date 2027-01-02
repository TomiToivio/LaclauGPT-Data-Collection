"""Offline checks for post identity and incomplete page captures."""

import pytest

from collection.tiktok.database import source_filter
from collection.tiktok.diagnosis import _scope


@pytest.mark.parametrize("value", [None, {}, [], 1, "", "  "])
def test_query_requires_a_text_identity(value: object) -> None:
    with pytest.raises(ValueError, match="source_url"):
        source_filter(value)


def test_identity_is_preserved() -> None:
    url = "https://example.invalid/item"
    assert source_filter(url) == {"source_url": url}


def test_incomplete_capture_has_no_scope() -> None:
    opening = '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">'
    assert _scope(opening * 1000) == {}
    assert _scope(opening + "null</script>") == {}
    assert _scope(opening + '{"__DEFAULT_SCOPE__":{"item":1}}</script>') == {"item": 1}
