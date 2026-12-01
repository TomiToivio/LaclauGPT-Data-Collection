// Isolated opt-in version of the existing response-stream capture pattern.
browser.webRequest.onBeforeRequest.addListener(details => {
  if (!/\/api\/(?:post|challenge)\/item_list|\/api\/user\/playlist|\/api\/search\/(?:item_list|general\/full)/.test(details.url)) return;
  const filter = browser.webRequest.filterResponseData(details.requestId);
  const decoder = new TextDecoder();
  let body = "";
  let size = 0;
  filter.ondata = event => {
    filter.write(event.data);
    size += event.data.byteLength;
    if (size <= 8 * 1024 * 1024) body += decoder.decode(event.data, {stream:true});
  };
  filter.onerror = () => { try { filter.disconnect(); } catch {} };
  filter.onstop = async () => {
    filter.close();
    if (size > 8 * 1024 * 1024) return;
    const {token, enabled} = await browser.storage.local.get(["token", "enabled"]);
    if (!enabled || !token) return;
    try {
      const tab = await browser.tabs.get(details.tabId);
      const result = await fetch("http://127.0.0.1:8771/capture", {
        method:"POST", credentials:"omit",
        headers:{"Content-Type":"application/json", "Authorization":"Bearer " + token},
        body:JSON.stringify({url:details.url, tab:tab.url, body:body + decoder.decode()})
      });
      if (!result.ok) console.warn("TikTok pilot capture rejected", result.status);
    } catch { console.warn("TikTok pilot backend unavailable"); }
  };
}, {urls:["https://www.tiktok.com/*"]}, ["blocking"]);
