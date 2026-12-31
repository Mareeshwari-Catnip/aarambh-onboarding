/* Notification bell: polls the server every few seconds, shows a toast for new items
   and lets the user open / mark them read. Works on every page that has a
   .top-actions or .reg-user container. Pages can listen for the "aarambh:notify"
   event to refresh their own data the moment something new arrives. */
(() => {
  "use strict";
  const host = document.querySelector(".top-actions") || document.querySelector(".reg-user");
  if (!host) return;

  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ago = (iso) => {
    const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return new Date(iso).toLocaleDateString();
  };

  const wrap = document.createElement("div");
  wrap.className = "bell-wrap";
  wrap.innerHTML = `
    <button type="button" class="bell" aria-label="Notifications" aria-expanded="false">
      <svg viewBox="0 0 24 24"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/></svg>
      <span class="bell-count" hidden>0</span>
    </button>
    <div class="bell-panel" hidden>
      <div class="bell-head"><b>Notifications</b><button type="button" class="bell-all">Mark all read</button></div>
      <ul class="bell-list"></ul>
    </div>`;
  host.prepend(wrap);
  const toasts = document.createElement("div");
  toasts.className = "toasts";
  document.body.appendChild(toasts);

  const btn = wrap.querySelector(".bell"), panel = wrap.querySelector(".bell-panel");
  const count = wrap.querySelector(".bell-count"), list = wrap.querySelector(".bell-list");
  let lastId = null;

  function toast(n) {
    const t = document.createElement("a");
    t.className = "toast";
    t.href = n.link || "#";
    t.innerHTML = `<b>${esc(n.title)}</b><span>${esc(n.body)}</span>`;
    toasts.appendChild(t);
    setTimeout(() => t.classList.add("out"), 6000);
    setTimeout(() => t.remove(), 6600);
  }

  function render(d) {
    count.hidden = !d.unread;
    count.textContent = d.unread > 99 ? "99+" : d.unread;
    list.innerHTML = d.items.length
      ? d.items.map((n) => `<li class="${n.read_at ? "" : "unread"}" data-id="${n.id}" data-link="${esc(n.link)}">
            <b>${esc(n.title)}</b><span>${esc(n.body)}</span><time>${ago(n.created_at)}</time></li>`).join("")
      : '<li class="none">You are all caught up.</li>';
  }

  async function poll() {
    try {
      const r = await fetch("/api/notifications", { credentials: "same-origin", cache: "no-store" });
      if (!r.ok) return;
      const d = await r.json();
      const maxId = d.items.length ? d.items[0].id : 0;
      if (lastId !== null && maxId > lastId) {
        d.items.filter((n) => n.id > lastId && !n.read_at).reverse().forEach(toast);
        window.dispatchEvent(new CustomEvent("aarambh:notify", { detail: d }));
      }
      lastId = maxId;
      render(d);
    } catch (_) { /* offline: try again next tick */ }
  }

  const post = (ids) => fetch("/api/notifications/read", {
    method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(ids ? { ids } : {}),
  }).then(poll);

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    panel.hidden = !panel.hidden;
    btn.setAttribute("aria-expanded", String(!panel.hidden));
  });
  document.addEventListener("click", (e) => { if (!wrap.contains(e.target)) panel.hidden = true; });
  wrap.querySelector(".bell-all").addEventListener("click", () => post());
  list.addEventListener("click", async (e) => {
    const li = e.target.closest("li[data-id]");
    if (!li) return;
    await post([Number(li.dataset.id)]);
    const link = li.dataset.link;
    if (link && link !== location.pathname + location.search) location.href = link;
    else panel.hidden = true;
  });

  poll();
  setInterval(poll, 6000);
})();
