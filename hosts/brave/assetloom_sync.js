// Sends the saved cards (Favorites) to AssetLoom on this computer, for its Online tab.
//
// Only the cards themselves are sent: name, maker, picture and the page they were saved from. The
// source links found by scans stay here. Nothing leaves this computer: the address is 127.0.0.1, and
// when AssetLoom isn't running the attempt is dropped and made again on the next page you open.
// The receiving half is assetloom/bravecards.py in AssetLoom.
(() => {
  const URL_ = "http://127.0.0.1:47613/brave-cards";
  const CARDS = "crfFavoriteAssetsV1";
  const EVERY = 60 * 1000;        // at most once a minute while browsing; a changed list goes at once
  let last = 0;
  let timer = null;

  async function send() {
    last = Date.now();
    try {
      const assets = (await chrome.storage.local.get(CARDS))[CARDS];
      if (!Array.isArray(assets)) return;
      const cards = assets.map(a => ({
        id: a.id, name: a.name, artist: a.artist, sku: a.sku, compatible: a.compatible,
        imageUrl: a.imageUrl, sourceUrl: a.sourceUrl, savedAt: a.savedAt
      }));
      await fetch(URL_, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ format: "CRF-ASSETLOOM-SYNC", assets: cards }),
        signal: AbortSignal.timeout(5000)
      });
    } catch (_) { /* AssetLoom isn't running */ }
  }

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || !changes[CARDS]) return;
    clearTimeout(timer);
    timer = setTimeout(send, 500);
  });
  // Every page that opens wakes the extension with a message; Saved Assets does so too.
  chrome.runtime.onMessage.addListener(msg => {
    if (msg?.type === "CRF_GET_FAVORITES" || Date.now() - last > EVERY) send();
  });
  send();
})();
