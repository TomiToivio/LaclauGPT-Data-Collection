"""Offline optional news extraction compatibility checks; never call crawlers."""
from __future__ import annotations

import argparse
import importlib.metadata
import json

from laclaugpt_data_collection.models import CanonicalRecord, NormalizedRecord

URL = "https://example.com/fixture"
TEXT = (
    "This synthetic article about artificial intelligence discusses public "
    "policy and research. It exists solely for local integration testing."
)
HTML = (
    '<html><head><title>Fixture article</title></head><body>'
    '<article class="content"><h1>Fixture article</h1>'
    + ("<p>" + TEXT + "</p>") * 8 + "</article></body></html>"
)


def probe(package: str) -> dict[str, object]:
    if package == "finnish-media-scrapers":
        from finnish_media_scrapers.htmltotext import extract_text_from_yle_html

        text = extract_text_from_yle_html(HTML)
        title = "Fixture article"
    elif package == "news-please":
        from newsplease import NewsPlease

        article = NewsPlease.from_html(HTML, url=URL)
        text, title = article.maintext, article.title
    else:
        from newspaper import Article

        article = Article(URL)
        article.set_html(HTML)
        article.parse()
        text, title = article.text, article.title
    if not text or TEXT not in text:
        raise ValueError("fixture article content missing")
    record = NormalizedRecord(document_id="fixture", source_url=URL, platform="rss", text=text)
    record.content.title = title
    restored = CanonicalRecord.model_validate(record.model_dump())
    assert restored.content.text == text
    assert not restored.content.media_references
    return {"package": package, "version": importlib.metadata.version(package),
            "text_chars": len(text), "canonical_roundtrip": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", choices=["finnish-media-scrapers", "news-please", "newspaper3k"])
    print(json.dumps(probe(parser.parse_args().package)))
