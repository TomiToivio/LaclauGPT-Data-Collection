/**
 * LaclauGPT Collector — tour navigation layer.
 *
 * The backend owns the study configuration and returns one navigation row per
 * configured account/page URL. This script refreshes that tour before every
 * visit so study-window changes and config edits take effect without reloading
 * the extension. With no backend reachable, navigation stays idle — passive
 * capture on pages the researcher visits still works.
 *
 * ONE TAB, NEVER A SECOND WINDOW. Two rules learned on the live capture profiles:
 *   * loading the add-on adds nothing: the tour waits one interval before its first
 *     visit, so attaching the extension cannot open a tab by itself;
 *   * the tour drives the tab that is already there (the active tab of the browser)
 *     instead of creating one per visit, and never closes it — closing the last tab
 *     would take the window with it, which is the churn that made platforms throttle us.
 *
 * This replaces the legacy TikTok content-script auto-navigation
 * (search/hashtag/user jumps driven by a hard-coded in-extension target
 * list): target lists are sensitive configuration and now live only in the
 * backend's ignored local study config.
 *
 * Academic research use only.
 */

(() => {
  "use strict";

  const VISIT_INTERVAL_MS = 300000;
  const SCROLL_INTERVAL_MS = 3000;
  const SCROLLS_PER_VISIT = 10;

  let nextIndex = 0;
  let busy = false;

  async function fetchTour() {
    try {
      const response = await globalThis.LaclauGPTBackend.request("/tour");
      if (!response.ok) {
        console.warn(`[laclaugpt-collector] /tour returned ${response.status}`);
        return null;
      }
      return await response.json();
    } catch (error) {
      console.warn("[laclaugpt-collector] local backend /tour unavailable", error);
      return null;
    }
  }

  /** The tab the tour drives: the active one, so a visit never opens a tab. */
  async function tourTab() {
    const queries = [
      { active: true, currentWindow: true },
      { active: true, lastFocusedWindow: true },
      { active: true },
      {},
    ];
    for (const query of queries) {
      try {
        const tabs = await browser.tabs.query(query);
        const usable = tabs.find(
          (tab) =>
            typeof tab.id === "number" &&
            tab.incognito !== true &&
            !String(tab.url || "").startsWith("about:"),
        );
        if (usable) return usable;
      } catch (error) {
        console.warn("[laclaugpt-collector] tab query failed", query, error);
      }
    }
    return null;
  }

  async function visitNext() {
    if (busy || globalThis.manualHold) return;

    const tour = await fetchTour();
    const accounts = Array.isArray(tour?.accounts) ? tour.accounts : [];
    if (globalThis.manualHold || tour?.paused || !tour?.active || accounts.length === 0) return;

    const item = accounts[nextIndex % accounts.length];
    nextIndex = (nextIndex + 1) % accounts.length;
    const url = item?.url;
    if (!url) return;

    busy = true;
    try {
      if (item.platform === "publisher") {
        try { await collectPublisher(item); } finally { busy = false; }
        return;
      }

      const tab = await tourTab();
      if (!tab) {
        // No tab to drive and no permission to make one: the browser owns windows,
        // the tour only borrows the tab that is already open.
        console.warn("[laclaugpt-collector] no tab to drive; skipping this visit");
        busy = false;
        return;
      }

      if (globalThis.manualHold) { busy = false; return; }
      if (tab.url !== url) {
        await browser.tabs.update(tab.id, { url, active: true });
      }

      let scrolls = 0;
      const timer = setInterval(async () => {
        if (globalThis.manualHold) { clearInterval(timer); busy = false; return; }
        scrolls += 1;
        try {
          await browser.tabs.sendMessage(tab.id, { action: "scroll" });
        } catch {}

        if (scrolls >= SCROLLS_PER_VISIT) {
          clearInterval(timer);
          busy = false;
        }
      }, SCROLL_INTERVAL_MS);
    } catch (error) {
      console.warn("[laclaugpt-collector] navigation failed", item, error);
      busy = false;
    }
  }

  setInterval(visitNext, VISIT_INTERVAL_MS);
  // Deliberately no immediate visitNext(): loading the add-on must not open or
  // navigate anything. The first visit happens one interval after load.
})();
