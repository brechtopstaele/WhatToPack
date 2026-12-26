// The trip page: ticking (also without a connection), undo, and what others change.
(function () {
  const config = JSON.parse(document.getElementById("trip-config").textContent);
  const text = config.text;
  const toast = document.getElementById("toast");
  const connection = document.getElementById("connection");
  const PENDING = `wtp-pending-${config.uid}`;
  const OPEN = `wtp-open-${config.uid}`;
  let csrf = document.querySelector('meta[name="csrf-token"]').content;
  let structure = config.structure;
  let changes = 0;  // counts what this page sent, so an older answer never overwrites it

  const rows = () => [...document.querySelectorAll("[data-item-id]")];
  const read = (key, fallback) => {
    try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
  };
  const write = (key, value) => {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private window */ }
  };

  // Lists: open what was open before, or the one in the address

  const lists = [...document.querySelectorAll(".packing-list")];
  const remember = () => write(OPEN, lists.filter((l) => l.open).map((l) => l.id));
  function openOnly(id) {
    if (!lists.some((l) => l.id === id)) return false;
    lists.forEach((l) => { l.open = l.id === id; });
    return true;
  }
  if (!openOnly(location.hash.slice(1))) {
    const open = read(OPEN, null);
    if (open) lists.forEach((l) => { l.open = open.includes(l.id); });
  }
  lists.forEach((list) => list.querySelector("summary").addEventListener("click", () => {
    history.replaceState(null, "", location.pathname);
    setTimeout(remember);
  }));
  document.querySelectorAll(".list-links a").forEach((link) => link.addEventListener("click", () => {
    openOnly(link.hash.slice(1));
    remember();
  }));

  let openBeforePrint = [];
  addEventListener("beforeprint", () => {
    openBeforePrint = lists.map((l) => l.open);
    lists.forEach((l) => { l.open = true; });
  });
  addEventListener("afterprint", () => lists.forEach((l, i) => { l.open = openBeforePrint[i]; }));
  document.getElementById("print").addEventListener("click", () => print());

  const hide = document.getElementById("hidePacked");
  const showHidden = () => document.body.classList.toggle("hide-packed", hide.checked);
  hide.checked = read("wtp-hide-packed", false);
  hide.addEventListener("change", () => { write("wtp-hide-packed", hide.checked); showHidden(); });
  showHidden();

  // Messages with buttons, such as undo

  let toastTimer;
  function say(message, ...buttons) {
    clearTimeout(toastTimer);
    toast.replaceChildren(Object.assign(document.createElement("span"), { textContent: message }));
    for (const [label, action] of buttons) {
      const button = Object.assign(document.createElement("button"), { textContent: label, type: "button" });
      button.addEventListener("click", () => { toast.hidden = true; action(); });
      toast.append(button);
    }
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, 10000);
  }

  // Showing

  function showPacked(row, packed) {
    const button = row.querySelector(".toggle-packed");
    button.textContent = packed ? "✓" : "☐";
    button.setAttribute("aria-pressed", packed);
    row.classList.toggle("is-packed", packed);
  }

  function showCounts() {
    const count = (root) => [root.querySelectorAll(".item.is-packed").length, root.querySelectorAll(".item").length];
    const [packed, total] = count(document);
    const bar = document.getElementById("progressBarFill");
    bar.style.width = (total ? Math.round((packed / total) * 100) : 0) + "%";
    bar.parentElement.setAttribute("aria-valuenow", packed);
    bar.parentElement.setAttribute("aria-valuemax", total);
    document.getElementById("progressText").textContent = `${packed} / ${total} ${text.packed}`;
    lists.forEach((list) => document.querySelectorAll(`[data-count="${list.dataset.list}"]`).forEach((el) => {
      el.textContent = count(list).join("/");
    }));
  }

  // Talking to the server

  async function post(url, body) {
    changes++;
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify(body || {}),
      });
      if (response.status === 401) location.reload();  // signed out: shows the sign-in page
      if (!response.ok) throw Object.assign(new Error(`HTTP ${response.status}`), { status: response.status });
      return await response.json();
    } finally {
      changes++;
    }
  }

  // Ticks are kept on this device until the server has them.

  let pending = read(PENDING, {});
  let sending = null;
  function showPending() {
    rows().forEach((row) => {
      if (row.dataset.itemId in pending) showPacked(row, pending[row.dataset.itemId]);
    });
    showCounts();
  }

  async function sendPending() {
    for (const packed of [true, false]) {
      const ids = Object.keys(pending).filter((id) => pending[id] === packed);
      if (!ids.length) continue;
      const send = () => post(`/api/trips/${config.id}/packed`, { ids: ids.map(Number), packed });
      try {
        await send().catch(async (error) => {
          if (error.status !== 400) throw error;
          const state = await fetch(config.stateUrl, { headers: { "Accept": "application/json" } });
          csrf = (await state.json()).csrf;  // a page opened without a connection can have an old one
          return send();
        });
      } catch (error) {
        const refused = error.status >= 400 && error.status < 500 && error.status !== 401;
        connection.hidden = refused;
        if (!refused) return;  // no connection: the next round tries again
        say(text.failed);
      }
      ids.forEach((id) => { if (pending[id] === packed) delete pending[id]; });
      write(PENDING, pending);
    }
    if (!Object.keys(pending).length) connection.hidden = true;
  }
  function flush() {
    sending = (sending || Promise.resolve()).then(sendPending);
    return sending;
  }

  function setPacked(changedRows, packed) {
    changedRows.forEach((row) => { pending[row.dataset.itemId] = packed; });
    write(PENDING, pending);
    showPending();
    flush().then(() => setTimeout(refresh, 1000));
  }

  // Show what others change on this trip

  const isTyping = () => [...document.querySelectorAll('.add-item [name="name"]')].some((i) => i.value)
    || document.getElementById("importFile").files.length > 0;

  function reloadFor(newStructure) {
    if (isTyping() || sessionStorage.getItem("wtp-reloaded") === newStructure) return;
    sessionStorage.setItem("wtp-reloaded", newStructure);
    location.reload();
  }

  async function refresh() {
    if (document.hidden) return;
    if (Object.keys(pending).length) await flush();
    const before = changes;
    try {
      const response = await fetch(config.stateUrl, { headers: { "Accept": "application/json" } });
      if (before !== changes) return;
      if (!response.ok) {
        if ([401, 404].includes(response.status) && !isTyping()) location.reload();
        return;
      }
      const state = await response.json();
      if (before !== changes) return;
      const offline = response.headers.has("X-From-Cache");
      connection.hidden = !offline;
      if (state.structure !== structure) {
        if (!offline) reloadFor(state.structure);
        return;
      }
      rows().forEach((row) => {
        const item = state.items[row.dataset.itemId];
        if (!item) return;
        showPacked(row, item.packed);
        row.querySelector(".item-qty").textContent = item.quantity;
      });
      showPending();
    } catch (error) {
      connection.hidden = false;
    }
  }

  showPending();
  refresh();
  setInterval(refresh, 10000);
  document.addEventListener("visibilitychange", refresh);
  addEventListener("online", refresh);

  // Lets the service worker keep a current copy of the start page, see sw.js.
  if (navigator.serviceWorker?.controller) fetch("/trips").catch(() => {});

  if (config.weatherDue) {
    post(`/api/trips/${config.id}/weather`).then((data) => {
      if (data.changed && !isTyping()) location.reload();
    }).catch(() => { /* tried again later */ });
  }

  // Buttons on the items

  async function changeQuantity(row, delta, button) {
    button.disabled = true;
    try {
      row.querySelector(".item-qty").textContent = (await post(`/api/items/${row.dataset.itemId}/qty`, { delta })).quantity;
    } catch (error) {
      say(text.failed);
    } finally {
      button.disabled = false;
    }
  }

  async function deleteItem(row) {
    const url = `/api/items/${row.dataset.itemId}`;
    const next = row.nextElementSibling, parent = row.parentElement;
    const attempt = async (path) => {
      try {
        return await post(url + path);
      } catch (error) {
        say(text.failed);
        return null;
      }
    };
    const deleted = await attempt("/delete");
    if (!deleted) return;
    row.remove();
    structure = deleted.structure;
    showCounts();
    const buttons = [[text.undo, async () => {
      const restored = await attempt("/restore");
      if (!restored) return;
      parent.insertBefore(row, next && next.parentElement === parent ? next : null);
      structure = restored.structure;
      showCounts();
    }]];
    if ("canNever" in row.dataset) {
      buttons.push([text.never, async () => { if (await attempt("/never")) say(text.neverSaved); }]);
    }
    say(text.deleted, ...buttons);
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    const row = event.target.closest("[data-item-id]");
    if (!button) return;
    if (button.matches(".pack-all")) {
      const open = [...button.closest(".group").querySelectorAll(".item:not(.is-packed)")];
      if (!open.length) return;
      setPacked(open, true);
      say(text.allPacked, [text.undo, () => setPacked(open, false)]);
    } else if (row && button.matches(".toggle-packed")) {
      const packed = !row.classList.contains("is-packed");
      setPacked([row], packed);
      if (packed && hide.checked) say(text.oneHidden, [text.undo, () => setPacked([row], false)]);
    } else if (row && button.matches(".qty-dec, .qty-inc")) {
      changeQuantity(row, button.matches(".qty-inc") ? 1 : -1, button);
    } else if (row && button.matches(".delete-item")) {
      deleteItem(row);
    }
  });

  document.getElementById("importBtn").addEventListener("click", async () => {
    const file = document.getElementById("importFile").files[0];
    if (!file) return say(text.chooseFile);
    try {
      await post(config.importUrl, JSON.parse(await file.text()));
      location.reload();
    } catch (error) {
      say(text.importFailed);
    }
  });
})();
