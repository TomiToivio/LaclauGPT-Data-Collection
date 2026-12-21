"use strict";
const el = id => document.getElementById(id);
let frozen, running = false;
const hold = session => browser.runtime.sendMessage({type:"manualHold", session});
const saved = async () => (await browser.storage.local.get("manualSession")).manualSession;
function showPair(pair) {
  for (const id of ["session", "origin", "study"]) {
    if (pair && !pair.unpaired) el(id).value = pair[id];
    el(id).disabled = !!pair && !pair.unpaired;
  }
}
saved().then(showPair);
async function run(action) {
  if (action === "reset") {
    if (!confirm("Only reset a failed pairing. No remote observations will be released. Automatic collection stays paused until you pair again.")) return;
    await browser.storage.local.set({manualSession:{unpaired:true}});
    showPair(null);
    el("token").value = "";
    el("status").textContent = "Paused. Enter the correct pairing details.";
    return;
  }
  const origin = new URL(el("origin").value);
  if (origin.protocol !== "https:" || origin.href !== origin.origin + "/" ||
      origin.username || origin.password) throw Error("Enter a trusted HTTPS origin.");
  const session = el("session").value.trim(), study = el("study").value;
  const token = el("token").value.trim();
  if (!token || !/^[a-f0-9]{32}$/.test(session)) throw Error("Enter your pairing details.");
  if (action === "start" && !await browser.permissions.request({origins:[origin.origin+"/*"]}))
    throw Error("Permission denied.");
  let pair = await saved();
  const [tab] = await browser.tabs.query({active:true,currentWindow:true});
  if ((!pair || pair.unpaired) && action === "start") {
    pair = {origin:origin.origin, session, study, tab:tab.id};
    if (!await hold(pair)) throw Error("Could not pause capture.");
    showPair(pair);
  }
  if (!pair || pair.session !== session || pair.origin !== origin.origin || pair.study !== study)
    throw Error("Reconnect to your original study.");
  const body = {action, session, study};
  if (action === "observe") {
    if (tab.id !== pair.tab || tab.incognito || !tab.active ||
        !(await browser.windows.get(tab.windowId)).focused) throw Error("Use the original visible tab.");
    const url = new URL(tab.url);
    if (url.protocol !== "https:" || url.username || url.password ||
        !/^(?:www\.)?(?:x\.com|twitter\.com|instagram\.com|tiktok\.com)$/.test(url.hostname) ||
        !/^\/(?:[\w]+\/status\/\d+|(?:p|reel)\/[\w-]+|@[\w.]+\/video\/\d+)\/?$/.test(url.pathname))
      throw Error("Open an approved public post.");
    body.url = url.origin + url.pathname;
    body.context = el("contextChoice").value;
  }
  if (action === "note") Object.assign(body, {text: el("text").value, kind: el("kind").value,
    observation: el("items").value});
  if (action === "submit") {
    if (!frozen || !el("ack").checked) throw Error("Review the frozen list first.");
    body.report = Object.fromEntries(new FormData(el("report")));
    body.manifest = frozen;
  }
  if (action === "discard" && !confirm("Discard without releasing any observations?")) return;
  const response = await fetch(pair.origin+"/ethnography/session", {
    method:"POST", credentials:"omit", cache:"no-store", redirect:"error",
    referrerPolicy:"no-referrer", signal:AbortSignal.timeout(15000),
    headers:{"Content-Type":"application/json",Authorization:"Bearer "+token}, body:JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "Retry the same request.");
  el("items").replaceChildren(...result.items.map(item => new Option(item.url,item.id)));
  el("items").selectedIndex = result.items.length-1;
  if (action === "note") el("text").value = "";
  frozen = result.manifest;
  el("ack").checked = false;
  el("ack").disabled = result.state !== "stopped_awaiting_report";
  el("status").textContent = result.state + " · " + result.items.length + " captured " +
    (result.receipt ? " · Receipt " + result.receipt : "");
  if (result.receipt || result.state === "discarded") {
    await hold(null);
    showPair(null);
    el("token").value = el("text").value = "";
    el("report").reset();
  }
}
for (const button of document.querySelectorAll("button")) button.onclick = async () => {
  if (running) return;
  running = true;
  try { await run(button.id); }
  catch (err) { el("status").textContent = "Capture error · " + err.message; }
  finally { running = false; }
};
