"""Issue #714: a CMS that publishes its date only inside an embedded page object.

The Eduskunta announcement page has no <time>, no `datePublished`, no meta tag, and does not contain
the human-readable date as text. It carries ~40 `startPublish` values in a JavaScript literal: navigation
pages, tag pages, content blocks — and the *first* one belongs to the site front page, dated 2025. A
pattern that matched the first `startPublish` would date a December 2026 press release as January 2025
and hand it to the pipeline as fact.

The match is therefore scoped: only the object whose `routeSegment` equals the page's own last path
segment is accepted, and a page whose own object is absent returns None — an undated record is excluded
visibly by the handoff, a wrongly dated one is not.
"""

from __future__ import annotations

from laclaugpt_data_collection.web_fetch import _published

URL = "https://www.eduskunta.fi/fi/tiedotteet/datakeskusten-saantely-ja-lapsiperhekoyhyys-puhuttivat-eduskunnan-kyselytunnilla"

#: Shape of the real page: neighbouring objects first, the page's own object last, as the CMS emits it.
EMBEDDED = """
<script>window.__DATA__ = {{
  navigation: {{routeSegment:'paasivu', url:'/fi/', startPublish:'2025-01-31T13:30:41Z'}},
  sidebar: {{routeSegment:'valtion-vuoden-2027-talousarvion-ainoa-kasittely-alkaa-maanantaina',
            url:'/fi/tiedotteet/muu/', startPublish:'2026-12-10T07:58:30Z'}},
  tag: {{routeSegment:'eu-asiat', url:'/fi/meta/tagit/eu-asiat/', startPublish:'2026-01-15T08:50:20Z'}},
  page: {{contentType:['Page','AnnouncementPage'], routeSegment:'datakeskusten-saantely-ja-lapsiperhekoyhyys-puhuttivat-eduskunnan-kyselytunnilla',
         url:'/fi/tiedotteet/datakeskusten-saantely-ja-lapsiperhekoyhyys-puhuttivat-eduskunnan-kyselytunnilla/',
         startPublish:'2026-12-10T16:40:47Z', stopPublish:null}}
}};</script>
"""


def test_the_pages_own_object_supplies_the_date_not_a_neighbour():
    assert _published(EMBEDDED, url=URL) == "2026-12-10T16:40:47Z"


def test_the_first_start_publish_on_the_page_is_not_used():
    """The front page's 2025 date comes first in the document and must not win."""
    assert _published(EMBEDDED, url=URL) != "2025-01-31T13:30:41Z"


def test_a_page_whose_own_object_is_absent_stays_undated():
    foreign = EMBEDDED.replace(
        "datakeskusten-saantely-ja-lapsiperhekoyhyys-puhuttivat-eduskunnan-kyselytunnilla",
        "someone-elses-page",
    )
    assert _published(foreign, url=URL) is None


def test_a_meta_tag_still_wins_over_the_embedded_literal():
    html = '<meta property="article:published_time" content="2026-12-09T08:00:00Z">' + EMBEDDED
    assert _published(html, url=URL) == "2026-12-09T08:00:00Z"


def test_an_ordinary_page_without_either_route_stays_undated():
    assert _published("<html><body>no dates here</body></html>", url=URL) is None
