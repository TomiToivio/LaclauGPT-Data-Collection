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

The extension talks to a **localhost-only** backend:

| Endpoint | Used for |
| --- | --- |
| `POST http://127.0.0.1:8765/capture` | page/API capture envelope |
| `GET http://127.0.0.1:8765/status` | backend/study status shown in the extension |
| `POST http://127.0.0.1:8765/media-capture` | optional media reference capture |

Run the backend with the study config and a runtime data root:

```bash
laclaugpt-capture \
  --study-config data/config/ai26.yaml \
  --data-root data \
  --host 127.0.0.1 \
  --port 8765
```

The convenience wrapper `scripts/run_firefox_study.sh <study-config> <data-root> [port]` runs the same command and pins the bind address to loopback.

Verify the backend before touching Firefox:

```bash
curl -s -X POST http://127.0.0.1:8765/ping
# {"ok": true, "collector": "...", "active": true}
```

`data/` is runtime data and is ignored by Git. Use a path outside the repository for real research projects when practical.

## Firefox development install

1. Open `about:debugging` in Firefox.
2. Choose **This Firefox**.
3. Choose **Load Temporary Add-on**.
4. Select `browser/firefox/manifest.json`.
5. Start the backend (see above) and confirm `/ping` answers.
6. Navigate to a public source and click the extension button to capture the current page.
7. Confirm the capture reached the backend with `GET http://127.0.0.1:8765/status`.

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
