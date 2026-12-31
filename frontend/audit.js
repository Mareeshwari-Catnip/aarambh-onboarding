(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const CAND_STATUS = ["registration_pending", "document_pending", "hr_review_pending", "approved", "rejected", "employee_created", "onboarding_in_progress", "completed"];
  const TASK_STATUS = ["assigned", "submitted", "changes_requested", "approved"];
  const RUN_STATUS = ["assigned", "nothing_new", "no_templates", "failed"];
  const pretty = (s) => String(s).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

  // Which filter boxes each tab has. kind: text | select | date
  const TABS = {
    audit: { label: "Audit log", filters: [
      { k: "q", t: "text", ph: "Search action, details, name" }, { k: "actor", t: "text", ph: "Done by (name or ID)" },
      { k: "role", t: "select", all: "Any role", opts: ["hr", "it", "candidate", "bot", "system"] },
      { k: "category", t: "select", all: "Any area", dyn: "categories" }, { k: "action", t: "select", all: "Any action", dyn: "actions" },
      { k: "status", t: "select", all: "Any result", opts: ["success", "failed"] },
      { k: "candidate_id", t: "text", ph: "Candidate ID" }, { k: "date_from", t: "date", ph: "From" }, { k: "date_to", t: "date", ph: "To" }] },
    candidates: { label: "Candidates", filters: [
      { k: "q", t: "text", ph: "Search name, email, position" }, { k: "status", t: "select", all: "Any status", opts: CAND_STATUS },
      { k: "project", t: "select", all: "Any project", dyn: "projects" }, { k: "date_from", t: "date" }, { k: "date_to", t: "date" }] },
    tasks: { label: "Tasks", filters: [
      { k: "q", t: "text", ph: "Search task, candidate" }, { k: "status", t: "select", all: "Any status", opts: TASK_STATUS },
      { k: "project", t: "select", all: "Any project", dyn: "projects" }, { k: "mandatory", t: "select", all: "Mandatory or not", opts: ["yes", "no"] },
      { k: "candidate_id", t: "text", ph: "Candidate ID" }, { k: "date_from", t: "date" }, { k: "date_to", t: "date" }] },
    "bot-runs": { label: "Task bot runs", filters: [
      { k: "q", t: "text", ph: "Search name, project, message" }, { k: "status", t: "select", all: "Any result", opts: RUN_STATUS },
      { k: "project", t: "select", all: "Any project", dyn: "projects" }, { k: "candidate_id", t: "text", ph: "Candidate ID" },
      { k: "date_from", t: "date" }, { k: "date_to", t: "date" }] },
  };
  let tab = "audit", page = 1, pages = 1, dyn = { actions: [], categories: [], projects: [] }, timer = null;

  async function api(url) {
    const r = await fetch(url, { credentials: "same-origin", cache: "no-store" });
    if (r.status === 401) { location.replace("/login.html"); throw new Error("auth"); }
    const b = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(b.detail || "Something went wrong.");
    return b;
  }
  const vals = () => Object.fromEntries([...$("filters").elements].filter((e) => e.name && e.value.trim()).map((e) => [e.name, e.value.trim()]));
  const qs = (extra) => new URLSearchParams({ ...vals(), ...extra }).toString();

  function buildFilters() {
    const keep = vals();
    $("filters").innerHTML = TABS[tab].filters.map((f) => {
      if (f.t === "select") {
        const opts = f.opts || dyn[f.dyn] || [];
        return `<select name="${f.k}" aria-label="${esc(f.all)}"><option value="">${esc(f.all)}</option>${opts.map((o) => `<option value="${esc(o)}" ${keep[f.k] === o ? "selected" : ""}>${esc(f.opts ? pretty(o) : o)}</option>`).join("")}</select>`;
      }
      if (f.t === "date") return `<input type="date" name="${f.k}" aria-label="${esc(f.ph || f.k)}" title="${esc(f.ph || (f.k === "date_from" ? "From" : "To"))}" value="${esc(keep[f.k] || "")}">`;
      return `<input type="search" name="${f.k}" placeholder="${esc(f.ph)}" value="${esc(keep[f.k] || "")}">`;
    }).join("") + '<button type="button" class="btn ghost sm" id="clear">Clear filters</button>';
    $("clear").onclick = () => { $("filters").reset(); [...$("filters").elements].forEach((e) => { if (e.name) e.value = ""; }); page = 1; load(); };
  }

  function cell(k, v) {
    if (v === null || v === undefined || v === "") return "-";
    if (v === true) return "Yes"; if (v === false) return "No";
    if (k === "status" && typeof v === "string") return `<span class="chip">${esc(pretty(v))}</span>`;
    return esc(typeof v === "string" && /^[a-z]+(_[a-z]+)+$/.test(v) ? pretty(v) : v);
  }

  async function load() {
    $("count").textContent = "Loading...";
    try {
      const d = await api(`/api/hr/data/${tab}?` + qs(tab === "audit" ? { page, page_size: 25 } : {}));
      if (d.actions) {
        const changed = d.actions.length !== dyn.actions.length || d.categories.length !== dyn.categories.length;
        dyn.actions = d.actions; dyn.categories = d.categories;
        if (changed && !$("filters").contains(document.activeElement)) buildFilters();
      }
      const cols = (d.columns || []).map((c) => (Array.isArray(c) ? c : [c[0], c[1]]));
      $("thead").innerHTML = "<tr>" + cols.map((c) => `<th>${esc(c[1])}</th>`).join("") + "</tr>";
      $("tbody").innerHTML = d.rows.length ? d.rows.map((r) => "<tr>" + cols.map((c) => `<td>${cell(c[0], r[c[0]])}</td>`).join("") + "</tr>").join("")
        : `<tr><td colspan="${cols.length}" class="hint" style="padding:18px">No records match these filters.</td></tr>`;
      $("count").textContent = `${d.total} record${d.total === 1 ? "" : "s"}${d.capped ? " (first 500 shown; the export has all of them)" : ""}`;
      const paged = tab === "audit"; $("pager").hidden = !paged;
      if (paged) { pages = Math.max(1, Math.ceil(d.total / d.page_size)); $("pageInfo").textContent = `Page ${page} of ${pages}`; $("prev").disabled = page <= 1; $("next").disabled = page >= pages; }
    } catch (ex) { if (ex.message !== "auth") $("count").textContent = ex.message; }
  }
  function schedule() { clearTimeout(timer); timer = setTimeout(() => { page = 1; load(); }, 350); }
  $("filters").addEventListener("input", schedule);
  $("filters").addEventListener("change", schedule);
  $("filters").addEventListener("submit", (e) => e.preventDefault());
  $("prev").onclick = () => { if (page > 1) { page--; load(); } };
  $("next").onclick = () => { if (page < pages) { page++; load(); } };
  // downloads: same filters, whole result (not just this page)
  const download = (fmt) => { location.href = `/api/hr/data/${tab}?` + qs({ format: fmt }); };
  $("expCsv").onclick = () => download("csv");
  $("expXlsx").onclick = () => download("xlsx");
  $("tabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tab]"); if (!b) return;
    tab = b.dataset.tab; page = 1;
    $("tabs").querySelectorAll("button").forEach((x) => x.classList.toggle("ghost", x !== b));
    buildFilters(); load();
  });
  api("/api/auth/me").then((u) => {
    $("userName").textContent = u.full_name || "HR";
    $("avatar").textContent = (u.full_name || "HR").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  }).catch(() => {});
  $("logoutBtn").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    location.replace("/login.html");
  });
  api("/api/hr/projects").then((d) => { dyn.projects = d.projects; buildFilters(); }).catch(() => {});
  buildFilters(); load();
})();