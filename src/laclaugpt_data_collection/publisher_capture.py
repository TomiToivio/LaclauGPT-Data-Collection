"""AI26 Firefox fallback for the publisher origins covered by the add-on."""
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .models import CollectionProvenance, NormalizedRecord

ORIGINS = {
    "afl_cio": "aflcio.org",
    "left_european_parliament": "left.eu",
    "sanders": "www.sanders.senate.gov",
    "open_future": "assembly.openfuture.eu",
    "ideas_letter": "www.theideasletter.org",
}


def supported_url(name, url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == ORIGINS.get(name)


def publisher_rows(inventory):
    path = Path(inventory)
    if not path.is_file():
        return {}
    rows = tomllib.loads(path.read_text(encoding="utf-8")).get("web_source", [])
    return {
        row["name"]: row for row in rows
        if row.get("enabled", row.get("active", True))
        and supported_url(row.get("name"), row.get("homepage", ""))
    }


def publisher_record(row, data, machine):
    from .ai26_laskin_runner import _stamp

    url = data["url"]
    text = data["text"].strip()
    if not supported_url(row["name"], url) or not 80 <= len(text) <= 200_000:
        raise ValueError("invalid publisher URL or article text")
    published = datetime.fromisoformat(data["published_at"]).isoformat()
    now = datetime.now(timezone.utc).isoformat()
    record = NormalizedRecord(
        platform="web", source_url=url, document_id=url, text=text, timestamp=published,
        collected_at=now, raw_payload=data,
        collection_provenance=CollectionProvenance(
            module="browser/firefox", visited_url=url, captured_at=now,
        ),
    )
    record.content.title = data.get("title", "")
    record.source.collection_method = "firefox"
    return _stamp(record, row, collection_id="ai26", worker_id=machine)
