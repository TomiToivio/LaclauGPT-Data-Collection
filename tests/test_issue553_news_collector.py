"""Finnish and Swedish news collection: keyword, paywall, body, translation (#553).

Each test here pins a decision the issue made explicitly, because each one is easy to implement in a way
that looks right and collects the wrong thing: a keyword rule applied uniformly across five publishers
widens three of them, a paywall check after the fetch has already spent the request, and a translation
merged into the body destroys the original quotation.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from laclaugpt_data_collection.collectors.news_fi_sv import (  # noqa: E402
    SOURCE_RULES,
    NewsItem,
    build_record_data,
    entry_qualifies,
    extract_body,
    is_paywalled,
    normalize_text,
    translate_markdown,
)


class TooManyRequestsError(Exception):
    """Stand-in for deep_translator's 429 error, so these tests need no optional dependency."""


def _script(name: str):
    """Import a repository script by path, so the CLI's own logic is testable."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------------------------------ the keyword rule


def test_yle_qualifies_on_a_category_but_hs_does_not() -> None:
    """The issue's rules differ per publisher; one shared predicate would silently widen three of them."""
    yle = SOURCE_RULES["yle_uutiset"]
    hs = SOURCE_RULES["helsingin_sanomat"]
    categories = ["Tekoäly"]

    assert (
        entry_qualifies(yle, title="Sää", description="Aurinkoista", categories=categories) is True
    )
    assert (
        entry_qualifies(hs, title="Sää", description="Aurinkoista", categories=categories) is False
    )


def test_keyword_is_matched_case_insensitively_through_entities() -> None:
    """Feed descriptions are HTML fragments: `teko&auml;ly` must match `tekoäly`."""
    rule = SOURCE_RULES["iltalehti"]

    assert normalize_text("teko&auml;ly") == "tekoäly"
    assert entry_qualifies(rule, title="TEKOÄLY mullistaa", description="", categories=[]) is True
    assert entry_qualifies(
        rule, title="", description="Koneoppiminen ja <b>tekoäly</b>", categories=[]
    )


def test_swedish_publisher_matches_the_swedish_phrase() -> None:
    rule = SOURCE_RULES["svenska_yle"]

    assert (
        entry_qualifies(
            rule, title="Artificiell intelligens i vården", description="", categories=[]
        )
        is True
    )
    assert (
        entry_qualifies(rule, title="Konstgjord intelligens", description="", categories=[])
        is False
    )


# ----------------------------------------------------------------------------------------- the paywall


def test_hs_subscriber_marker_is_refused_with_padding_cdata_and_case() -> None:
    """HS marks subscriber items inside CDATA with padding; the check runs before any article request."""
    hs = SOURCE_RULES["helsingin_sanomat"]

    assert is_paywalled(hs, [" Tilaajille "]) is True
    assert is_paywalled(hs, ["<![CDATA[TILAAJILLE]]>"]) is True
    assert is_paywalled(hs, ["Tekoäly"]) is False


def test_a_publisher_without_a_paywall_marker_never_refuses_on_category() -> None:
    assert is_paywalled(SOURCE_RULES["yle_uutiset"], ["Tilaajille"]) is False


# ------------------------------------------------------------------------------------ body extraction

ARTICLE_HTML = """<!doctype html><html><body>
<nav><a href="/">Etusivu</a> <a href="/x">Uutiset</a></nav>
<article>
  <h1>Tekoäly uutisoi itsestään</h1>
  <p>Ensimmäinen kappale artikkelista.</p>
  <script>window.tracker = 1;</script>
  <blockquote>”Sitaatti, joka on säilytettävä.”</blockquote>
  <p>Toinen kappale, jossa on <a href="https://esimerkki.fi">linkki</a>.</p>
  <aside>Lue myös: mainos</aside>
</article>
<footer>Copyright</footer>
</body></html>"""


@pytest.mark.parametrize("selector", ["article", "div.article-body", "section.article-body"])
def test_the_publisher_container_is_what_gets_extracted(selector: str) -> None:
    tag, _, klass = selector.partition(".")
    opening = f'<{tag} class="{klass}">' if klass else f"<{tag}>"
    html = ARTICLE_HTML.replace("<article>", opening).replace("</article>", f"</{tag}>")

    body = extract_body(html, selector)

    assert body["status"] == "ok"
    assert "Ensimmäinen kappale" in body["markdown"]
    assert "tracker" not in body["markdown"]  # script removed
    assert "Etusivu" not in body["markdown"]  # navigation removed
    assert "mainos" not in body["markdown"]  # aside removed
    assert "Copyright" not in body["markdown"]  # footer outside the container


def test_paragraph_boundaries_and_quotations_survive_as_markdown() -> None:
    body = extract_body(ARTICLE_HTML, "article")

    assert body["markdown"].splitlines()[0] == "# Tekoäly uutisoi itsestään"
    assert "> ”Sitaatti, joka on säilytettävä.”" in body["markdown"]
    assert "\n\n" in body["markdown"]


def test_a_redesigned_page_is_reported_rather_than_papered_over() -> None:
    """A missing container must be visible in the diagnostics, not become a page of navigation."""
    body = extract_body("<html><body><main><p>Uusi rakenne</p></main></body></html>", "article")

    assert body["status"] == "missing_container"
    assert body["markdown"] == ""


def test_empty_container_is_distinguished_from_missing_container() -> None:
    assert extract_body("<article></article>", "article")["status"] == "empty_container"


# ------------------------------------------------------------------------------------ the record shape


def _item(
    body_markdown: str = "# Otsikko\n\nLeipäteksti.", translation: dict | None = None
) -> NewsItem:
    item = NewsItem(
        source="helsingin_sanomat",
        url="https://www.hs.fi/tekoaly/art-2000001.html?utm_source=rss",
        canonical_url="https://www.hs.fi/tekoaly/art-2000001.html",
        title="Tekoäly uutisoi itsestään",
        language="fi",
        published="2026-12-01T06:00:00+02:00",
        categories=["Tekoäly"],
        body={
            "status": "ok",
            "selector": "article",
            "markdown": body_markdown,
            "text": body_markdown,
        },
        translation=translation or {},
        retrieval="http",
    )
    return item


def test_original_and_translation_are_separate_fields() -> None:
    """A translated passage must still resolve to what the publisher wrote."""
    item = _item(
        translation={
            "status": "ok",
            "text": "# Headline\n\nBody text.",
            "backend": "deep-translator/google",
            "target": "en",
        }
    )

    data = build_record_data(item)

    assert data["content"]["text"].startswith("# Otsikko")
    assert data["content"]["translated_text"].startswith("# Headline")
    assert data["content"]["language"] == "fi"
    stages = {entry["stage"] for entry in data["provenance"]}
    assert {"collection", "translation"} <= stages


def test_no_media_is_referenced_for_text_only_sources() -> None:
    data = build_record_data(_item())

    assert data["content"]["media_references"] == []
    assert data["content"]["file_references"] == []
    assert data["content"]["translated_text"] is None


def test_provenance_names_the_publisher_selector_and_scheme() -> None:
    data = build_record_data(_item())

    metadata = data["source"]["raw_metadata"]
    assert metadata["news_source"] == "helsingin_sanomat"
    assert metadata["body_selector"] == "article"
    assert data["source"]["collection_method"] == "http"


# ------------------------------------------------------------------------------------------ translation


def _fake_backend(monkeypatch, *, google=None, mymemory=None) -> None:
    """Install a fake `deep_translator` exposing the two backends the chain tries."""
    module = type(sys)("deep_translator")

    if google is not None:
        module.GoogleTranslator = google
    if mymemory is not None:
        module.MyMemoryTranslator = mymemory
    monkeypatch.setitem(sys.modules, "deep_translator", module)


class _Raises:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def __call__(self, *args, **kwargs):
        error = self.error

        class Backend:
            def translate(self, text: str) -> str:
                raise error

        return Backend()


class _Echo:
    def __init__(self, *args, **kwargs) -> None:
        self.kwargs = kwargs

    def translate(self, text: str) -> str:
        return f"[en] {text}"


def test_a_missing_translation_backend_is_a_status_not_a_crash(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "deep_translator", None)

    result = translate_markdown("# Otsikko", source_language="fi")

    assert result["status"] == "backend_unavailable"
    assert result["text"] == ""


def test_a_rate_limited_backend_falls_through_to_the_next_one(monkeypatch) -> None:
    """Measured on Laskin: Google answers 429 on the first request, so one backend translates nothing."""
    _fake_backend(monkeypatch, google=_Raises(TooManyRequestsError()), mymemory=_Echo)

    result = translate_markdown("# Otsikko\n\nLeipäteksti.", source_language="fi")

    assert result["status"] == "ok"
    assert result["backend"] == "deep-translator/mymemory"
    assert result["text"] == "[en] # Otsikko\n\n[en] Leipäteksti."
    assert result["attempts"] == ["deep-translator/google"]


def test_a_partial_translation_is_discarded_rather_than_mixed(monkeypatch) -> None:
    """If a backend dies mid-document the next backend restarts, so no record mixes two engines."""

    class DiesOnSecond:
        def __init__(self, *args, **kwargs) -> None:
            self.calls = 0

        def translate(self, text: str) -> str:
            self.calls += 1
            if self.calls == 2:
                raise TimeoutError("slow")
            return f"[google] {text}"

    _fake_backend(monkeypatch, google=DiesOnSecond, mymemory=_Echo)

    result = translate_markdown("# Otsikko\n\nLeipäteksti.", source_language="fi")

    assert result["status"] == "ok"
    assert result["backend"] == "deep-translator/mymemory"
    assert "[google]" not in result["text"]


def test_when_every_backend_fails_the_status_names_them(monkeypatch) -> None:
    _fake_backend(
        monkeypatch, google=_Raises(TooManyRequestsError()), mymemory=_Raises(ConnectionError())
    )

    result = translate_markdown("# Otsikko\n\nLeipäteksti.", source_language="fi")

    assert result["status"] == "failed"
    assert result["text"] == ""
    assert result["detail"] == (
        "deep-translator/google: TooManyRequestsError; deep-translator/mymemory: ConnectionError"
    )


def test_mymemory_receives_a_language_pair_it_accepts(monkeypatch) -> None:
    """MyMemory rejects `fi`; it needs `fi-FI`. A wrong code fails every request silently."""
    seen: dict[str, str] = {}

    class Recorder:
        def __init__(self, source: str, target: str) -> None:
            seen["source"], seen["target"] = source, target

        def translate(self, text: str) -> str:
            return text

    _fake_backend(monkeypatch, google=_Raises(TooManyRequestsError()), mymemory=Recorder)

    translate_markdown("# Otsikko", source_language="fi")

    assert seen == {"source": "fi-FI", "target": "en-GB"}


def test_an_oversized_block_is_refused_by_length_not_truncated(monkeypatch) -> None:
    _fake_backend(monkeypatch, google=_Echo, mymemory=_Echo)

    result = translate_markdown("x" * 60, source_language="fi", max_chars=50)

    assert result["status"] == "too_long"


# ------------------------------------------------------------------------------- feed-level accounting

FEED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>HS</title>
<item><title>Tekoäly mullistaa terveydenhuollon</title>
  <link>https://www.hs.fi/tekoaly/art-1.html</link>
  <description><![CDATA[<p>Juttu tekoälystä.</p>]]></description>
  <category>Tekoäly</category></item>
<item><title>Tekoäly ja työelämä</title><link>https://www.hs.fi/tekoaly/art-2.html</link>
  <description><![CDATA[<p>Analyysi.</p>]]></description>
  <category><![CDATA[ Tilaajille ]]></category></item>
<item><title>Kuntavaalit</title><link>https://www.hs.fi/kunta/art-3.html</link>
  <description>Paikallispolitiikkaa.</description>
  <category><![CDATA[TILAAJILLE]]></category></item>
<item><title>Sää</title><link>https://www.hs.fi/saa/art-4.html</link>
  <description>Aurinkoista.</description></item>
</channel></rss>"""


def test_every_refusal_reason_is_counted() -> None:
    """A quiet week and a broken filter must be distinguishable in the run report."""
    pytest.importorskip("feedparser", reason="the news collector needs the [feeds] extra")
    module = _script("collect_news_fi_sv")

    admitted, counts = module.qualified_entries(FEED_XML.encode("utf-8"), "helsingin_sanomat")

    # Two subscriber items (one of which also mentions the keyword: the paywall wins) and one
    # article without the keyword leave exactly one admissible article.
    assert counts == {"entries": 4, "paywalled": 2, "no_keyword": 1}
    assert [entry["url"] for entry in admitted] == ["https://www.hs.fi/tekoaly/art-1.html"]


def test_tracking_parameters_do_not_create_a_second_identity(monkeypatch) -> None:
    from laclaugpt_data_collection.web_fetch import canonicalize_source_url

    assert canonicalize_source_url(
        "https://www.hs.fi/tekoaly/art-1.html?utm_source=rss&utm_medium=feed"
    ) == canonicalize_source_url("https://www.hs.fi/tekoaly/art-1.html")
