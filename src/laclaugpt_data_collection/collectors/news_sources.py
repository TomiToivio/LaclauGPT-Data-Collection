"""The five mainstream news sources, in one table (#553).

Two collectors read this table and neither may hold its own copy:

* `collectors/news.py` — the **runner** path, driven by `news_profile` rows in
  `configs/studies/ai26.sources.example.toml`, inside the hourly RSS rotation;
* `collectors/news_fi_sv.py` — the **standalone** path, its own two-hourly wrapper, with refusal
  accounting and a status-reporting translation chain.

They were written by different sessions minutes apart and both originally carried the five sources as
their own literals. Two tables drift: a selector fixed in one place leaves the other extracting
navigation, and nothing fails. The matrix test `tests/test_issue553_source_table.py` pins that both
modules agree with this file, so the drift is a red test rather than a quiet corpus defect.

`profile` keys are the manifest's `news_profile` values, because the deployed configuration already
names them. The standalone collector's historical names are kept as aliases in `ALIASES` — renaming a
key that appears in logs and run reports would break older evidence for no gain.
"""

from __future__ import annotations

NEWS_SOURCES: dict[str, dict[str, object]] = {
    "yle_fi": {
        "feed_url": "https://yle.fi/rss/uutiset/tuoreimmat",
        "language": "fi",
        "keyword": "tekoäly",
        "selector": "article",
        "match_categories": True,
        "paywall_markers": (),
        "domain": "yle.fi",
    },
    "yle_sv": {
        "feed_url": "https://svenska.yle.fi/rss/senaste-nytt",
        "language": "sv",
        "keyword": "artificiell intelligens",
        "selector": "article",
        "match_categories": True,
        "paywall_markers": (),
        "domain": "yle.fi",
    },
    "hs": {
        "feed_url": "https://www.hs.fi/rss/tuoreimmat.xml",
        "language": "fi",
        "keyword": "tekoäly",
        "selector": "article",
        "match_categories": False,
        "paywall_markers": ("tilaajille",),
        "domain": "hs.fi",
    },
    "iltalehti": {
        "feed_url": "https://www.iltalehti.fi/rss/rss.xml",
        "language": "fi",
        "keyword": "tekoäly",
        "selector": "div.article-body",
        "match_categories": False,
        "paywall_markers": (),
        "domain": "iltalehti.fi",
    },
    "ilta_sanomat": {
        "feed_url": "https://www.is.fi/rss/tuoreimmat.xml",
        "language": "fi",
        "keyword": "tekoäly",
        "selector": "section.article-body",
        "match_categories": False,
        "paywall_markers": (),
        "domain": "is.fi",
    },
}

#: Names used by the standalone collector (and in its run reports) -> canonical profile key.
ALIASES: dict[str, str] = {
    "yle_uutiset": "yle_fi",
    "svenska_yle": "yle_sv",
    "helsingin_sanomat": "hs",
}


def profile(name: str) -> dict[str, object]:
    """Resolve a canonical key or a historical alias to one source's rule."""
    return NEWS_SOURCES[ALIASES.get(name, name)]
