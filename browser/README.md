# Firefox extension

`browser/firefox/` is the canonical LaclauGPT browser capture extension.

## Install (Firefox, temporary add-on)

1. Open `about:debugging#/runtime/this-firefox`.
2. "Load Temporary Add-on…" and select `browser/firefox/manifest.json`.
3. Start the Python capture backend (see `docs/CAPTURE_BACKEND.md`):
   the extension defaults to `http://127.0.0.1:8765`.
4. To point the extension at another local backend, set `backend_url` in the
   extension storage (e.g. via `about:debugging` → Inspect →
   `browser.storage.local.set({ backend_url: "http://127.0.0.1:9000" })`).
   Never commit a study-specific backend address.

## Files

- `manifest.json` — MV2 manifest, minimal permissions (see
  `docs/EXTENSION_PRIVACY.md` for the full privacy contract).
- `capture.js` — response-body interception → POST `/capture` on the backend.
  Platform detection + endpoint matchers; site traffic forwarded untouched.
- `content.js` — scrolling for tour visits; embedded page-state JSON
  forwarding (TikTok SIGI/UNIVERSAL data, Instagram embedded JSON).
- `navigation.js` — tour navigation driven by the backend's `/tour` endpoint.

## Design lineage

- 2024 `LaclauGPT-TikTok-Scraper` (CC0): response interception pattern,
  byte-exact forwarding of the site's own response stream, TikTok
  comment/user/challenge endpoints (salvaged here).
- `LaclauGPT-Discourse-Analysis` collector: multi-platform matchers, backend
  POST architecture, tour navigation, embedded-state forwarding.

The legacy in-extension hard-coded target lists (searches/usernames/hashtags
in content.js) are deliberately NOT carried over: target lists are sensitive
operational configuration and live in the backend's ignored local study
config, never in this public repository.

## Optional researcher sessions

The sidebar uses only a researcher-approved HTTPS origin. It sends a bearer token in
memory and asks for host access only for that origin. Pair with a study-issued
32-character session ID and a token from `de_access.mint_token`. Reconnect to the
same ID with a renewed token after expiry. Stop freezes the list. Review it before
submitting the field report. If the receipt is lost, reconnect to the same session.
Automatic capture and tours pause for the profile while the sidebar holds the session.
Use a dedicated research profile. Do not clear extension storage to end a session.

The endpoint is disabled by default. An operator can inject an
`ethnography_session.ManualCapture` as `CaptureServer(manual_capture=..., ...)`.
Use a private Mongo database, a site signing secret, project and dataset, study,
current project memberships and revoked token IDs, and a reviewed mapping from
exact public post permalinks to (platform, native post ID, stable account ID).
Keep these outside Git. Expose only POST /ethnography/session through the trusted
HTTPS proxy, keeping the capture server on loopback. Keep tokens out of proxy logs.
The limits are 32 KiB per request, 60 operations per session per UTC minute,
500 observations and a 12-hour hold. Expired sessions cannot release records.
Researchers can discard them after re-pairing. Only explicit Collect This actions
on individual posts count. Counts describe selected observations, never all views.
The report prompts follow the fieldwork topics in
[Palonen et al. (2026), pp. 174–175](https://hrcak.srce.hr/file/508014#page=8).
Private text stays outside the job payload. The existing job lease store receives
one deterministic ethnography job per submitted observation.

Edited collaboratively by Tomi Toivio (tomi.toivio@helsinki.fi), LaclauGPT, Language and Internet.

AI (愛) - Don't Collapse The Wave Function!
