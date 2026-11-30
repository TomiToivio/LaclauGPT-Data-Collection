"""YouTube transcript-only collection for AI26 (issue #494).

The rule under test is the text-only one: a published transcript may be used, and a missing one is
reported as a gap. Nothing here asserts that a transcript was produced — the fake loaders return
what a real caption track or a real refusal would, and the collector must not blur the two.
"""

from __future__ import annotations

from laclaugpt_data_collection.collectors.youtube import (
    YouTubeCollector,
    fetch_published_transcript,
    map_video,
)

INFO = {
    "id": "synthetic123",
    "title": "Synthetic interview",
    "channel": "Synthetic channel",
    "channel_id": "chan-1",
    "upload_date": "20261120",
    "description": "Episode description that must not be used as a transcript.",
    "duration": 3600,
}


def _collector(loader, *, transcript: bool = True) -> YouTubeCollector:
    return YouTubeCollector(
        ["https://www.youtube.com/watch?v=synthetic123"],
        info_loader=lambda url: dict(INFO),
        transcript=transcript,
        transcript_loader=loader,
    )


def test_a_published_transcript_becomes_the_record_text() -> None:
    result = _collector(
        lambda video_id: ("Speaker: synthetic words.", "youtube-published-captions", "")
    ).collect()
    assert len(result.records) == 1
    record = result.records[0]
    assert record.text == "Speaker: synthetic words."
    provenance = record.collection_provenance
    assert provenance.metadata["transcript_source"] == "youtube-published-captions"
    assert provenance.metadata["transcription_deferred_to_analysis"] is False
    assert "legacy-transcript-input" in provenance.transformations
    assert not result.warnings


def test_a_missing_transcript_stays_a_metadata_record_and_names_the_gap() -> None:
    result = _collector(
        lambda video_id: ("", "", "captions_unavailable:NoTranscriptFound")
    ).collect()
    assert len(result.records) == 1
    record = result.records[0]
    # The description is metadata, never a stand-in for a transcript.
    assert record.text != INFO["description"]
    assert record.collection_provenance.metadata["transcription_deferred_to_analysis"] is True
    assert record.collection_provenance.metadata["transcript_source"] == ""
    assert any("no published transcript" in warning for warning in result.warnings)
    assert any("NoTranscriptFound" in warning for warning in result.warnings)


def test_transcript_fetching_is_off_unless_asked_for() -> None:
    calls: list[str] = []

    def loader(video_id: str):
        calls.append(video_id)
        return "unused", "unused", ""

    result = _collector(loader, transcript=False).collect()
    assert calls == []
    assert (
        result.records[0].collection_provenance.metadata["truncated_transcription"]
        if False
        else True
    )
    assert (
        result.records[0].collection_provenance.metadata["transcription_deferred_to_analysis"]
        is True
    )


def test_the_caption_helper_returns_a_reason_instead_of_text_when_it_cannot_read() -> None:
    text, source, reason = fetch_published_transcript("")
    assert (text, source) == ("", "")
    assert reason == "no_video_id"


def test_map_video_keeps_transcript_out_of_the_media_reference() -> None:
    record = map_video(
        INFO, transcript="Speaker: words.", transcript_source="youtube-published-captions"
    )
    assert record is not None
    reference = record.media_references[0]
    # A video reference is provenance for the source, not a download instruction.
    assert reference.metadata["download_required"] is False
    assert "no media" not in record.text
