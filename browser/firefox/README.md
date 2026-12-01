# Firefox browser collector

This extension is the canonical browser-assisted capture client for LaclauGPT Data Collection.

## What it captures

Capture is user-triggered by clicking the extension button. The extension sends a small envelope containing:

- current page URL
- detected platform label
- capture timestamp
- conservative page text/description
- Open Graph image/video references when present
- document title

It does **not** contain credentials, cookies, session storage, browser profiles, study target lists or authentication headers.

## Where data goes

The default endpoint is:

```text
http://127.0.0.1:8765/capture
```

Run the local capture service with:

```bash
laclaugpt-capture --database state/captures.sqlite3
```

The SQLite path is runtime data and is ignored by Git. Use a path outside the repository for real research projects when practical.

## Firefox development install

1. Open `about:debugging` in Firefox.
2. Choose **This Firefox**.
3. Choose **Load Temporary Add-on**.
4. Select `browser/firefox/manifest.json`.
5. Start `laclaugpt-capture` locally.
6. Navigate to a public source and click the extension button to capture the current page.

## Automatic TikTok media path

The extension also contains an explicit, backend-controlled response observer for
public TikTok API and video responses. It is inactive unless `/status` advertises
`capture_media_inline: true`; normal AI26 collection remains text-only. When the
AI26 TikTok pilot is enabled (#568), TikTok video bytes are posted once to
`/media-capture` and are never modified (`filter.write(event.data)` maintains the
site's own response). The media request is bounded by
`capture_media_max_bytes`; credentials, cookies and authorization headers are not
sent. See `docs/AI26_TIKTOK_PILOT.md` for the operator runbook and the private
Allas/Mongo requirements.

## Permissions

The extension requests only storage, active-tab access, localhost HTTP access for
the capture service, and explicit platform host permissions for the supported
public TikTok, Instagram, X/Twitter and TikTok CDN endpoints. It does not request
cookies, history or broad `<all_urls>` access. Automatic response interception is
limited to the declared platform endpoints and is controlled by the backend's
`/status` response.

## Privacy and research safety

Do not add real target lists, private endpoints, credentials or cookies to this directory. Do not commit captured payloads or browser profiles. If a future specialized extension needs broader permissions, document exactly what is captured, why the permission is needed, whether collection is automatic, and how the researcher starts/stops it.

The automatic interception in `capture.js` is the current, backend-gated
implementation described above. `docs/COLLECTOR_MIGRATION.md` remains the history
of how the extension moved from click-only capture to this controlled path.
