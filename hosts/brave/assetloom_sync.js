// Connects the saved cards (Favorites) with the Online tab of AssetLoom on this computer.
//
// The cards go to AssetLoom when it starts and after every change. What is pressed on a card there
// (Show in Brave, Mark downloaded, Remove, Undo) is done here, and pictures that a shop only gives to a browser are
// fetched here. Nothing leaves this computer: the address is 127.0.0.1. When AssetLoom isn't running
// the attempt is dropped and made again a minute later.
// The other half is assetloom/bravecards.py in AssetLoom.
(() => {
  const BASE = "http://127.0.0.1:47613";
  const CARDS = "crfFavoriteAssetsV1";
  const SOURCES = "crfFavoriteSourceCards_v1";
  const STATUS = "crfFavoriteDownloadStatusV1";
  const PENDING = "crfFavoritePendingDownloadIdsV1";      // kept by favorite_download_tracker.js
  const PICTURES_AT_ONCE = 4;

  const post = (path, body, timeout, type = "application/json") => fetch(BASE + path, {
    method: "POST", headers: { "Content-Type": type }, body, signal: AbortSignal.timeout(timeout)
  });

  // ---- the cards. One after the other, so that an older list never arrives after a newer one.
  let chain = Promise.resolve(false);
  function send(done = []) {
    chain = chain.then(async () => {
      const kept = await chrome.storage.local.get([CARDS, SOURCES, STATUS]);
      if (!Array.isArray(kept[CARDS])) return !done.length;
      const answer = await post("/brave-cards", JSON.stringify({
        format: "CRF-ASSETLOOM-SYNC", assets: kept[CARDS], sources: kept[SOURCES] || {},
        downloadStatuses: kept[STATUS] || {}, done
      }), 10000);
      return answer.ok;
    }).catch(() => false);
    return chain;
  }

  // ---- what was pressed in AssetLoom
  async function setStatus(id, record) {
    const rows = { ...((await chrome.storage.local.get(STATUS))[STATUS] || {}) };
    if (record) rows[id] = record; else delete rows[id];
    await chrome.storage.local.set({ [STATUS]: rows });
    if (!record) {      // a download that is still running must not bring the status back
      const pending = (await chrome.storage.session.get(PENDING))[PENDING] || {};
      await chrome.storage.session.set({
        [PENDING]: Object.fromEntries(Object.entries(pending).filter(([, row]) => String(row.assetId) !== id))
      });
    }
  }
  async function show(id) {
    await chrome.storage.session.set({ crfShowFavoriteV1: { id, at: Date.now() } });      // favorites.js goes there
    let tab;
    try { tab = await openFavoritesTab(); }
    catch (_) { await chrome.windows.create({ url: chrome.runtime.getURL("favorites.html"), focused: true }); return; }
    if (Number.isInteger(tab?.windowId)) {
      const { state } = await chrome.windows.get(tab.windowId);
      await chrome.windows.update(tab.windowId, state === "minimized" ? { state: "normal", focused: true } : { focused: true });
    }
  }
  async function perform(row) {
    const id = String(row.id || "");
    if (row.do === "show") await show(id);
    else if (row.do === "mark") await setStatus(id, { status: "manual", sourceHost: "", updatedAt: Date.now() });
    else if (row.do === "clear") await setStatus(id, null);
    else if (row.do === "remove") await removeFavoriteAsset({ id });
    else if (row.do === "restore" && row.asset) await saveFavoriteAsset(row.asset);
    else if (row.do === "open-url" && /^https?:\/\//i.test(String(row.url || ""))) {
      const tab = await chrome.tabs.create({ url: row.url, active: true });
      await chrome.windows.update(tab.windowId, { focused: true });
    }
  }

  // ---- pictures
  let loading = 0;
  async function small(url) {
    const answer = await fetch(url, { credentials: "include", signal: AbortSignal.timeout(15000) });
    if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
    const bitmap = await createImageBitmap(await answer.blob());
    const scale = Math.min(1, 640 / Math.max(bitmap.width, bitmap.height));
    const canvas = new OffscreenCanvas(Math.max(1, Math.round(bitmap.width * scale)), Math.max(1, Math.round(bitmap.height * scale)));
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    return canvas.convertToBlob({ type: "image/jpeg", quality: 0.9 });
  }
  async function sendPicture(row) {
    let picture = new Blob([]);        // empty: there is none
    try {
      try {
        if (!row.image) throw new Error("no picture saved");
        picture = await small(row.image);
      } catch (_) {
        const other = row.page ? await findFavoriteProductPageImage(row.page) : "";
        if (other) picture = await small(other);
      }
    } catch (_) { /* stays empty */ }
    await post(`/brave-picture?uid=${encodeURIComponent(row.uid)}`, picture, 10000, "application/octet-stream").catch(() => {});
  }

  // ---- the connection. AssetLoom answers within 20 seconds; each answer keeps this worker awake.
  let connected = false;
  async function connect() {
    if (connected) return;
    connected = true;
    try {
      if (!(await send())) return;
      while (true) {
        const answer = await post("/brave-wait", JSON.stringify({
          pictures: PICTURES_AT_ONCE - loading, version: chrome.runtime.getManifest().version
        }), 30000);
        if (!answer.ok) return;
        const work = await answer.json();
        await chrome.storage.session.get(PENDING);      // using the browser's own functions counts as being awake
        const done = [];
        for (const row of work.todo || []) {
          try { await perform(row); } catch (error) { console.warn("AssetLoom:", row.do, error); }
          done.push(row.n);
        }
        if (done.length && !(await send(done))) return;
        for (const row of work.pictures || []) {
          loading++;
          void sendPicture(row).finally(() => { loading--; });
        }
        // every slot is busy: don't ask in a circle
        if (loading >= PICTURES_AT_ONCE) await new Promise(resolve => setTimeout(resolve, 500));
      }
    } catch (_) { /* AssetLoom isn't running, or was closed */ } finally { connected = false; }
  }

  let timer = null;
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || !(changes[CARDS] || changes[SOURCES] || changes[STATUS])) return;
    clearTimeout(timer);
    timer = setTimeout(() => { if (connected) void send(); else void connect(); }, 300);
  });
  chrome.runtime.onMessage.addListener(() => { void connect(); });
  chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === "assetloom") void connect(); });
  chrome.alarms.create("assetloom", { periodInMinutes: 1 });
  void connect();
})();
