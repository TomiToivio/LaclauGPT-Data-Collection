# Browser capture extension

`browser/firefox/` contains the canonical Firefox collector: a **user-triggered
local workflow** that sends captures only to a loopback backend. It contains no
credentials, cookies, session storage, study target lists, private endpoints or
remote hosts.

The extension does not download media itself and does not silently capture
response bodies. Heavy work — normalization, durable storage, media download and
S3/Allas upload — belongs to the Python backend, so the browser layer stays thin.

## Components

| Part | Path |
| --- | --- |
| Extension (Manifest V2) | `browser/firefox/manifest.json` |
| Background capture layer | `browser/firefox/background.js`, `capture.js`, `navigation.js` |
| Content script | `browser/firefox/content.js` |
| Backend server | `src/laclaugpt_data_collection/capture_server.py` (`laclaugpt-capture`) |

## Local endpoints

The backend binds to `127.0.0.1:8765` by default and exposes:

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `http://127.0.0.1:8765/capture` | POST | capture envelope from the extension |
| `http://127.0.0.1:8765/media-capture` | POST | media reference capture |
| `http://127.0.0.1:8765/status` | GET | backend/study status (the extension displays it) |
| `http://127.0.0.1:8765/ping` | POST | health check |
| `http://127.0.0.1:8765/tour` | GET | the sequential navigation plan the extension follows |

Start it with the study config and a runtime data root:

```bash
laclaugpt-capture \
  --study-config data/config/ai26.yaml \
  --data-root data \
  --host 127.0.0.1 \
  --port 8765
```

`scripts/run_firefox_study.sh <study-config> <data-root> [port]` wraps the same
command and pins the bind address to loopback.

Health check:

```bash
curl -s -X POST http://127.0.0.1:8765/ping
# {"ok": true, "collector": "...", "active": true}
```

Keep the backend on loopback. For a browser on another machine, use an
authenticated SSH tunnel rather than binding the research capture service to a
public interface.

## Firefox development install

1. Open `about:debugging` in Firefox.
2. Choose **This Firefox**.
3. Choose **Load Temporary Add-on**.
4. Select `browser/firefox/manifest.json`.
5. Start the backend and confirm `/ping` answers.
6. Navigate to a public source and click the extension button to capture.
7. Confirm the record reached the backend via `GET /status`.

Only one variant of the extension should be loaded at a time. Two loaded
variants that share a `browser_specific_settings.gecko.id` collide in the
background scope, which surfaces as confusing `redeclaration of const ...`
errors.

## Privacy contract

See `docs/EXTENSION_PRIVACY.md` for what may leave the browser. In short: public
page/API payloads, canonical source URLs, page metadata and optional public media
references — never credentials, cookies, browser profiles or private target
lists.

## Migration map

| Historical source | Disposition |
| --- | --- |
| `collector/backend/records.py`, `normalize_captures.py` | Reimplemented by `models.py`, `normalize.py`, and `collectors/ingest.py`. |
| `collector/modules/*`, `bluesky.py` | Already represented by isolated platform parsers and Bluesky collector. |
| `collector/store.py` | Reimplemented by backend-neutral storage with SQLite local default. |
| `collector/backend/scheduler.py`, media download workers | Retained as future optional adapters; no scheduler or media download runs implicitly. |
| `collector/browser/*`, `collector/firefox/*` | Reimplemented as opt-in local browser boundary and the Firefox extension in `browser/firefox/`. |
| legacy TikTok scraper's study fields, `localhost:3000` endpoints, storage context | Deliberately excluded as project-specific/operational. |
