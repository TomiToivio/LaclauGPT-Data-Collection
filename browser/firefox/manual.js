// Fail closed until the persisted hold is known. A restart is not a release.
globalThis.manualHold = true;
const restored = browser.storage.local.get("manualSession").then(state => {
  globalThis.manualHold = !!state.manualSession;
});
browser.runtime.onMessage.addListener((message, sender) => {
  if (sender.url !== browser.runtime.getURL("sidebar.html") || message.type !== "manualHold") return;
  return restored.then(async () => {
    if (message.session) {
      globalThis.manualHold = true;
      await browser.storage.local.set({manualSession: message.session});
    } else {
      await browser.storage.local.remove("manualSession");
      globalThis.manualHold = false;
    }
    return true;
  });
});
