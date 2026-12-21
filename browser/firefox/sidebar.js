/**
 * LaclauGPT Collector — researcher session sidebar (#772).
 *
 * Drives the session hold through the local capture server's /ethnography/*
 * endpoints. The sidebar never decides eligibility: opening a session pauses
 * the automated tour server-side, stopping freezes the observation set, and
 * only a validated, human-written field report releases it through the
 * existing collection handoff.
 *
 * The session token is pasted by the researcher and kept in extension storage;
 * it is never baked into the add-on and never logged.
 */

(() => {
  "use strict";

  const BASE = "http://127.0.0.1:8765";
  const STORE_KEY = "laclaugpt.ethnography.session";

  const el = (id) => document.getElementById(id);
  const statusLine = el("status");
  const receipt = el("receipt");

  const show = (text, error) => {
    statusLine.textContent = text;
    statusLine.className = error ? "error" : "muted";
  };

  const sessionId = () => {
    const bytes = new Uint8Array(16);
    crypto.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  };

  const loadState = async () => {
    try {
      return await browser.storage.local.get(STORE_KEY);
    } catch {
      return {};
    }
  };

  const saveState = async (state) => {
    try {
      await browser.storage.local.set({ [STORE_KEY]: state });
    } catch (err) {
      show(`storage unavailable: ${err}`, true);
    }
  };

  const call = async (path, body) => {
    const token = el("token").value.trim();
    const response = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-LaclauGPT-Session-Token": token,
      },
      body: JSON.stringify(body),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    return payload;
  };

  const refresh = async () => {
    const state = await loadState();
    const current = state[STORE_KEY];
    if (!current?.session_id) {
      show("no session");
      return;
    }
    const response = await fetch(
      `${BASE}/ethnography/status?session_id=${encodeURIComponent(current.session_id)}`
    );
    if (!response.ok) {
      show("session not known to the server");
      return;
    }
    const payload = await response.json();
    show(
      `${payload.state} · ${payload.observations} captured · ${payload.duplicates_ignored} repeat(s) ignored` +
        (payload.tour_paused ? " · tour paused" : "")
    );
  };

  el("start").addEventListener("click", async () => {
    try {
      const id = sessionId();
      const payload = await call("/ethnography/session", {
        session_id: id,
        project: el("project").value.trim(),
        dataset: el("dataset").value.trim(),
        researcher: el("researcher").value.trim(),
        study: el("study").value,
      });
      await saveState({ [STORE_KEY]: { session_id: payload.session_id, study: el("study").value } });
      receipt.textContent = "";
      await refresh();
    } catch (err) {
      show(`start failed: ${err.message}`, true);
    }
  });

  el("stop").addEventListener("click", async () => {
    try {
      const state = await loadState();
      const current = state[STORE_KEY];
      if (!current?.session_id) throw new Error("no session");
      await call("/ethnography/stop", { session_id: current.session_id });
      await refresh();
    } catch (err) {
      show(`stop failed: ${err.message}`, true);
    }
  });

  el("discard").addEventListener("click", async () => {
    try {
      const state = await loadState();
      const current = state[STORE_KEY];
      if (!current?.session_id) throw new Error("no session");
      await call("/ethnography/discard", {
        session_id: current.session_id,
        reason: "researcher discarded from the sidebar",
      });
      await saveState({ [STORE_KEY]: undefined });
      receipt.textContent = "";
      await refresh();
    } catch (err) {
      show(`discard failed: ${err.message}`, true);
    }
  });

  el("submit").addEventListener("click", async () => {
    try {
      const state = await loadState();
      const current = state[STORE_KEY];
      if (!current?.session_id) throw new Error("no session");
      const narrative = el("report").value.trim();
      if (!narrative) throw new Error("the field report is written by the researcher");
      const now = new Date();
      const start = new Date(now.getTime() - 24 * 60 * 60 * 1000);
      const payload = await call("/ethnography/report", {
        session_id: current.session_id,
        report: {
          task_id: `ethnography-${current.session_id.slice(0, 12)}`,
          report_date: now.toISOString().slice(0, 10),
          window_start: start.toISOString(),
          window_end: now.toISOString(),
          author: { type: "human", reference: el("researcher").value.trim() || "researcher" },
          studies: [current.study],
          research_questions: [],
          methods: "browser ethnography session",
          observations: [
            {
              study: current.study,
              interpretation: narrative,
              evidence_urls: [],
              finding: "abstain",
            },
          ],
          limitations: ["single researcher session"],
        },
      });
      receipt.textContent =
        `submitted · report ${payload.report_id}\n` +
        `handoff ${payload.handoff_key} · ${payload.eligible_observations} observation(s)`;
      await refresh();
    } catch (err) {
      show(`submit failed: ${err.message}`, true);
    }
  });

  refresh();
})();
