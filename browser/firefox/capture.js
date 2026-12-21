/**
 * LaclauGPT Collector — Firefox capture layer.
 *
 * Canonical browser capture for LaclauGPT-Data-Collection. Design lineage:
 * the 2024 LaclauGPT-TikTok-Scraper (CC0) introduced response-body
 * interception with the site's own response stream left untouched; the
 * Discourse-Analysis collector generalised it to TikTok/Instagram/X with
 * platform detection. This version adds legacy-salvaged capture endpoints:
 * TikTok comment lists, user details and hashtag/challenge details.
 *
 * Parsing happens server-side in the Python package; this layer forwards
 * raw response bodies plus minimal provenance to the local backend.
 *
 * Privacy contract (docs/EXTENSION_PRIVACY.md): capture starts only on
 * configured platform API endpoints, bodies are forwarded to the locally
 * configured backend (default http://127.0.0.1:8765), no credentials,
 * cookies or browsing history are collected, and the website's own
 * response stream is forwarded byte-for-byte unchanged.
 *
 * Academic research use only.
 */

(() => {
  "use strict";

  const DEFAULT_BACKEND_URL = "http://127.0.0.1:8765";
  let backendUrl = DEFAULT_BACKEND_URL;
  let captureFileFallbackEnabled = false;
  const MAX_FALLBACK_BYTES = 8 * 1024 * 1024;
  let inlineMediaEnabled = false;
  let inlineMediaMaxBytes = 64 * 1024 * 1024;
  browser.storage.local.get({ backend_url: DEFAULT_BACKEND_URL, capture_file_fallback: false })
    .then(item => {
      const stored = (item.backend_url || "").toString().trim();
      backendUrl = stored.startsWith("http") ? stored : DEFAULT_BACKEND_URL;
      captureFileFallbackEnabled = item.capture_file_fallback === true;
      return refreshMediaConfig();
    })
    .catch(() => {});
  setInterval(() => { void refreshMediaConfig(); }, 60_000);

  const MATCHERS = {
    tiktok: /api\.tiktokv\.com|\/api\/(?:post|challenge)\/item_list|\/api\/user\/playlist|\/api\/search\/(?:item_list|general\/full)|\/api\/preload\/item_list|\/api\/comment\/list\/|\/api\/user\/detail\/|\/api\/challenge\/detail\//,
    // X serves its GraphQL timeline from api.x.com/graphql/<queryId>/<Name>
    // (measured 2026-12-06); the older x.com/i/api/graphql path still exists for
    // some endpoints. Accept both, and keep the host anchored so Instagram's
    // generic /graphql/query alternative cannot claim X responses.
    x: /(?:^|\.)(?:x|twitter)\.com\/(?:i\/api\/)?graphql(?:[/?]|$)|\/i\/api\/graphql(?:[/?]|$)/,
    instagram: /\/api\/v1\/|\/graphql\/query(?:[\/?]|$)/,
  };

  function platformFor(url) {
    for (const [platform, matcher] of Object.entries(MATCHERS)) {
      if (matcher.test(url || "")) return platform;
    }
    return null;
  }

  async function tabUrlFor(tabId) {
    if (tabId < 0) return "";
    try {
      const tab = await browser.tabs.get(tabId);
      return tab?.url || "";
    } catch {
      return "";
    }
  }

  // Opt-in only: raw response files can contain personal data before server-side redaction.
  async function fileDropCapture(payload) {
    if (globalThis.manualHold) return;
    if (!captureFileFallbackEnabled) return;
    const serialized = JSON.stringify(payload);
    if (new TextEncoder().encode(serialized).length > MAX_FALLBACK_BYTES) {
      console.warn("[laclaugpt-collector] fallback payload exceeds 8 MiB");
      return;
    }
    const filename = `ai26-captures/${new Date().toISOString().replace(/[:.]/g, "-")}-${Math.random().toString(36).slice(2)}.json`;
    const objectUrl = URL.createObjectURL(new Blob([serialized], {type: "application/json"}));
    try {
      await browser.downloads.download({
        url: objectUrl, filename, saveAs: false, conflictAction: "uniquify",
      });
      console.warn("[laclaugpt-collector] capture saved to local fallback:", filename);
    } catch (error) {
      console.error("[laclaugpt-collector] file-drop failed", error);
    } finally {
      setTimeout(() => URL.revokeObjectURL(objectUrl), 120000);
    }
  }

  async function postToBackend(payload) {
    if (globalThis.manualHold) return;
    // When AI26 fallback is enabled, probe both known loopback ports; never
    // submit AI26 records to a Brazil26 server merely because it answers.
    const candidates = captureFileFallbackEnabled
      ? [...new Set([backendUrl, "http://127.0.0.1:8765", "http://127.0.0.1:8766"])]
      : [backendUrl];
    for (const candidate of candidates) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 3500);
      try {
        if (captureFileFallbackEnabled) {
          const status = await fetch(`${candidate}/status`, {
            credentials: "omit", signal: controller.signal,
          });
          if (!status.ok || (await status.json()).study !== "ai26") continue;
        }
        if (globalThis.manualHold) return;
        const response = await fetch(`${candidate}/capture`, {
          method: "POST",
          credentials: "omit",
          headers: {"Accept": "application/json", "Content-Type": "application/json"},
          body: JSON.stringify(payload),
          signal: controller.signal,
        });
        if (response.ok) {
          backendUrl = candidate;
          if (captureFileFallbackEnabled && browser.browserAction) {
            void browser.browserAction.setBadgeText({text: "AI"});
            void browser.browserAction.setBadgeBackgroundColor({color: "#008344"});
          }
          return;
        }
        console.warn(`[laclaugpt-collector] backend ${candidate} returned ${response.status}`);
      } catch (error) {
        console.warn(`[laclaugpt-collector] backend unreachable at ${candidate}`, error);
      } finally {
        clearTimeout(timeout);
      }
    }
    if (captureFileFallbackEnabled && browser.browserAction) {
      void browser.browserAction.setBadgeText({text: "!"});
      void browser.browserAction.setBadgeBackgroundColor({color: "#b42318"});
    }
    await fileDropCapture(payload);
  }

  async function refreshMediaConfig() {
    try {
      const response = await fetch(`${backendUrl}/status`, { credentials: "omit" });
      if (!response.ok) return;
      const status = await response.json();
      inlineMediaEnabled = status.capture_media_inline === true;
      const configured = Number(status.capture_media_max_bytes);
      if (Number.isSafeInteger(configured) && configured > 0) {
        inlineMediaMaxBytes = configured;
      }
    } catch {
      inlineMediaEnabled = false;
    }
  }

  function responseHeader(details, name) {
    const header = (details.responseHeaders || []).find(
      item => (item.name || "").toLowerCase() === name,
    );
    return header?.value || "";
  }

  function responseMime(details) {
    return responseHeader(details, "content-type").split(";", 1)[0].trim().toLowerCase();
  }

  // TikTok delivers video over MSE: the <video> element plays a blob: URL and the actual file
  // arrives as an XHR/fetch, so its webRequest type is "xmlhttprequest", never "media". Requiring
  // "media" meant this branch could never arm for the one response that carries the bytes (#656).
  const TIKTOK_MEDIA_TYPES = new Set(["media", "xmlhttprequest", "other"]);
  // An MSE segment URL also answers video/*, so only a whole-file URL may be archived as the video.
  const TIKTOK_FULL_FILE = /\/video\/tos\//;
  const TIKTOK_SEGMENT_EXT = /\.(m4s|ts|m4a|mp4a|cmfv|cmfa)$/i;

  function isTikTokMedia(details) {
    if (!inlineMediaEnabled || !TIKTOK_MEDIA_TYPES.has(details.type)) return false;
    try {
      const url = new URL(details.url);
      const host = url.hostname.toLowerCase();
      const tiktokHost = ["tiktok.com", "tiktokcdn-eu.com"].some(
        suffix => host === suffix || host.endsWith(`.${suffix}`),
      );
      if (!tiktokHost || !responseMime(details).startsWith("video/")) return false;
      if (!TIKTOK_FULL_FILE.test(url.pathname)) return false;
      // A segment or a byte range answers 206 and carries Content-Range. Storing one would archive
      // a fragment as though it were the video, so only a whole-body 200 is the video. Measured on
      // the live player: the file itself is a plain 200 at /video/tos/…&mime_type=video_mp4.
      if (details.statusCode !== 200) return false;
      if (responseHeader(details, "content-range")) return false;
      if (TIKTOK_SEGMENT_EXT.test(url.pathname)) return false;
      return true;
    } catch {
      return false;
    }
  }

  async function postMediaToBackend(details, mimeType, chunks, byteSize) {
    if (globalThis.manualHold) return;
    const metadata = new TextEncoder().encode(JSON.stringify({
      url: details.url,
      // The page the media request came from. TikTok signs its play address per page
      // render and its CDN then answers from a different path than the page state holds,
      // so `url` alone cannot be traced back to the record (#178). `documentUrl` is the
      // stable key; `originUrl` is the older name for it.
      document_url: details.documentUrl || details.originUrl || "",
      mime_type: mimeType,
      status_code: details.statusCode,
      content_range: responseHeader(details, "content-range"),
      captured_at: new Date().toISOString(),
    }));
    const prefix = new Uint8Array(4);
    new DataView(prefix.buffer).setUint32(0, metadata.byteLength, false);
    try {
      const response = await fetch(`${backendUrl}/media-capture`, {
        method: "POST",
        credentials: "omit",
        headers: {
          "Accept": "application/json",
          "Content-Type": "application/octet-stream",
        },
        body: new Blob([prefix, metadata, ...chunks], {
          type: "application/octet-stream",
        }),
      });
      if (!response.ok) {
        console.warn(
          `[laclaugpt-collector] media handoff returned ${response.status}`,
          details.url,
          byteSize,
        );
      }
    } catch (error) {
      console.warn("[laclaugpt-collector] media handoff failed", details.url, error);
    }
  }
  function listener(details) {
    if (globalThis.manualHold) return;
    const platform = platformFor(details.url);
    const mediaCapture = isTikTokMedia(details);
    if (!platform && !mediaCapture) return;

    let filter;
    try {
      filter = browser.webRequest.filterResponseData(details.requestId);
    } catch (error) {
      console.warn("[laclaugpt-collector] cannot attach response filter", details.url, error);
      return;
    }

    const decoder = platform ? new TextDecoder("utf-8") : null;
    let responseData = "";
    const mediaChunks = [];
    let mediaBytes = 0;
    let mediaOverflow = false;

    filter.ondata = event => {
      if (decoder) {
        responseData += decoder.decode(event.data, { stream: true });
      } else if (!mediaOverflow) {
        mediaBytes += event.data.byteLength;
        if (mediaBytes <= inlineMediaMaxBytes) {
          mediaChunks.push(new Uint8Array(event.data));
        } else {
          mediaOverflow = true;
          mediaChunks.length = 0;
        }
      }
      filter.write(event.data);
    };

    filter.onerror = event => {
      console.warn(
        "[laclaugpt-collector] response filter error",
        platform || "tiktok-media",
        details.url,
        event.error,
      );
      try { filter.disconnect(); } catch {}
    };

    filter.onstop = async () => {
      if (decoder) responseData += decoder.decode();
      try { filter.disconnect(); } catch {}

      if (mediaCapture) {
        if (!mediaOverflow && mediaBytes > 0) {
          await postMediaToBackend(details, responseMime(details), mediaChunks, mediaBytes);
        } else if (mediaOverflow) {
          console.warn(
            "[laclaugpt-collector] media exceeds configured capture bound",
            details.url,
            inlineMediaMaxBytes,
          );
        }
        return;
      }

      const pageUrl = await tabUrlFor(details.tabId)
        || details.documentUrl || details.originUrl || "";
      await postToBackend({
        platform,
        api_url: details.url,
        platform_url: pageUrl,
        captured_at: new Date().toISOString(),
        body: responseData,
      });
    };
  }

  browser.webRequest.onHeadersReceived.addListener(
    listener,
    {
      urls: [
        "*://*.tiktok.com/*",
        "*://*.tiktokcdn-eu.com/*",
        "*://*.instagram.com/*",
        "*://*.x.com/*",
        "*://*.twitter.com/*",
      ],
      types: ["main_frame", "xmlhttprequest", "media"],
    },
    ["blocking", "responseHeaders"],
  );

  // content.js emits embedded page-state objects as {kind, body}. Keep this
  // envelope aligned so those captures reach the same canonical Python path
  // as intercepted API/GraphQL responses.
  browser.runtime.onMessage.addListener((message, sender) => {
    if (globalThis.manualHold) return;
    if (message?.type !== "embedded" || !Array.isArray(message.payloads)) {
      return undefined;
    }
    const pageUrl = sender?.tab?.url || message.page_url || "";
    for (const payload of message.payloads) {
      if (payload?.body === undefined) continue;
      void postToBackend({
        platform: message.platform,
        api_url: payload.kind || "embedded",
        platform_url: pageUrl,
        captured_at: new Date().toISOString(),
        body: JSON.stringify(payload.body),
      });
    }
    return undefined;
  });
})();