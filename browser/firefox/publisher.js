// Fetch only public HTML from the configured publisher, with Firefox TLS validation.
async function collectPublisher(item) {
  const origin = new URL(item.url).origin;
  async function page(url) {
    const response = await fetch(url, {
      credentials: "omit", redirect: "error", signal: AbortSignal.timeout(20000),
    });
    if (!response.ok || !response.headers.get("content-type")?.includes("text/html")) {
      throw new Error("Publisher unavailable");
    }
    const doc = new DOMParser().parseFromString(await response.text(), "text/html");
    if (/just a moment|access denied|verify you are human|attention required/i.test(doc.title)) {
      throw new Error("Publisher challenge");
    }
    return doc;
  }
  async function report(data) {
    const result = await LaclauGPTBackend.request("/publisher", {
      method: "POST", headers: {"Content-Type": "application/json", "X-LaclauGPT-Publisher": "1"},
      body: JSON.stringify({name: item.name, ...data}),
    });
    if (!result.ok) throw new Error("Publisher backend rejected capture");
  }
  let listing;
  try { listing = await page(item.url); } catch {
    await report({outcome: "access_constrained"});
    return;
  }
  const links = new Set();
  for (const anchor of listing.querySelectorAll("article a[href], main h2 a[href], main h3 a[href], main a[href]")) {
    const url = new URL(anchor.getAttribute("href"), item.url);
    if (url.origin !== origin || !url.href.startsWith(origin + "/") || url.search || url.hash ||
        url.pathname === "/" || url.href === item.url) continue;
    links.add(url.href);
    if (links.size >= 8) break;
  }
  let stored = false;
  let blocked = false;
  for (const url of links) {
    let doc;
    try { doc = await page(url); } catch { blocked = true; continue; }
    const root = doc.querySelector("article") || doc.querySelector("main");
    const date = doc.querySelector('meta[property="article:published_time"]')?.content ||
      root?.querySelector("time[datetime]")?.dateTime;
    if (!root || !date || Number.isNaN(Date.parse(date))) continue;
    const text = Array.from(root.querySelectorAll("p"), p => p.textContent.trim()).join("\n\n").trim();
    if (text.length < 80) continue;
    await report({outcome: "article", url, published_at: date, title: doc.title, text: text.slice(0, 200000)});
    stored = true;
  }
  if (!stored) await report({outcome: blocked ? "access_constrained" : "no_dated_article"});
}
