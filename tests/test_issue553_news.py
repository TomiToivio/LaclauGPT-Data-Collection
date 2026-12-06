from types import SimpleNamespace

import feedparser

from laclaugpt_data_collection.collectors import news
from laclaugpt_data_collection.models import CanonicalRecord


def test_filters():
    assert news.qualifies({"title": "TEKOÄLY!"}, "hs")
    assert not news.qualifies({"title": "tekoäly", "tags": [{"term": " Tilaajille "}]}, "hs")
    assert news.qualifies({"description": "<p>Artificiell intelligens</p>"}, "yle_sv")
    assert news.qualifies({"tags": [{"term": "Tekoäly"}]}, "yle_fi")
    assert not news.qualifies({"tags": [{"term": "Tekoäly"}]}, "iltalehti")
    assert news.qualifies({"summary": "tekoälyn tulevaisuus"}, "ilta_sanomat")


def test_fallback_translation_roundtrip(monkeypatch):
    entry = {"title": "tekoäly", "link": "https://www.iltalehti.fi/a/123",
             "published": "2026-12-01T01:00:00Z"}
    monkeypatch.setattr(feedparser, "parse", lambda _, **kwargs: SimpleNamespace(entries=[entry, entry]))
    calls = []

    def fetch(url, *, fetch_profile, **kwargs):
        calls.append(fetch_profile)
        if fetch_profile == "http":
            return None
        return url, '<div class="article-body"><h2>Otsikko</h2><p>Teksti</p><aside>ad</aside></div>'

    monkeypatch.setattr(news, "fetch_html_page", fetch)
    monkeypatch.setattr(news, "translate", lambda text, lang: "English " + text)
    seen = set()
    result = news.collect_news("feed", "iltalehti", limit=10, seen=seen)
    assert calls == ["http", "browser"]
    assert len(result.records) == 1
    record = CanonicalRecord.model_validate(result.records[0].model_dump())
    assert "## Otsikko" in record.content.text
    assert "ad" not in record.content.text
    assert record.content.translated_text.startswith("English")
    assert record.source.language == "fi"
    assert not record.content.media_references
    assert not news.collect_news("feed", "iltalehti", limit=10, seen=set(),
                                 already_collected=lambda _: True).records


def test_article_selectors():
    for _, _, selector, _, _ in news.PROFILES.values():
        tag = selector.split(".")[0]
        html = f'<{tag} class="article-body"><p>Body</p><script>noise</script></{tag}>'
        assert news.extract_article(html, selector) == "Body"
