(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const LABEL = { assigned: "To do", submitted: "Waiting for HR", changes_requested: "Changes needed", approved: "Approved" };
  const drafts = new Map();
  let tasks = [], last = "", pickFor = null;

  const toLogin = () => location.replace("/login.html");
  async function api(url, opts = {}) {
    const r = await fetch(url, { credentials: "same-origin", cache: "no-store", ...opts });
    if (r.status === 401) { toLogin(); throw new Error("auth"); }
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || "Something went wrong. Please try again.");
    return body;
  }

  function card(t) {
    const editable = t.status === "assigned" || t.status === "changes_requested";
    const due = t.due_date ? ` · Due ${esc(t.due_date)}` : "";
    const note = drafts.get(t.id) ?? t.candidate_note ?? "";
    let body = t.description ? `<p class="doc-help">${esc(t.description)}</p>` : "";
    if (t.status === "changes_requested" && t.hr_comment) body += `<div class="t-comment"><b>HR asks for changes:</b> ${esc(t.hr_comment)}</div>`;
    if (t.status === "approved" && t.hr_comment) body += `<div class="t-note"><b>HR:</b> ${esc(t.hr_comment)}</div>`;
    if (t.has_file) body += `<div class="t-note">📎 <a href="/api/candidate/tasks/${t.id}/file" target="_blank" rel="noopener">${esc(t.file_name)}</a></div>`;
    if (editable) {
      body += `<textarea data-note="${t.id}" placeholder="${t.requires_file ? "Add a note (optional)" : "Add a short note confirming you completed this task"}" maxlength="1000">${esc(note)}</textarea>
        <div class="t-actions">
          <button type="button" class="btn ghost sm" data-pick="${t.id}">${t.has_file ? "Replace file" : t.requires_file ? "Upload required file" : "Attach a file (optional)"}</button>
          <button type="button" class="btn sm" data-submit="${t.id}">Submit for HR approval</button>
          <small class="error" data-err="${t.id}"></small>
        </div>`;
    } else if (t.status === "submitted") {
      body += (t.candidate_note ? `<div class="t-note"><b>Your note:</b> ${esc(t.candidate_note)}</div>` : "") +
        '<div class="meta">Submitted. HR will review it and you will be notified.</div>';
    }
    return `<article class="task is-${t.status}">
      <header><div><h3>${esc(t.title)}</h3><div class="meta">${t.mandatory ? "Mandatory · " : ""}${t.requires_file ? "File required" : "Confirmation"}${due}</div></div>
      <span class="chip t-${t.status}">${LABEL[t.status]}</span></header>${body}</article>`;
  }

  function render(status) {
    const total = tasks.length, ok = tasks.filter((t) => t.status === "approved").length;
    $("sumBar").style.width = total ? Math.round((ok / total) * 100) + "%" : "0";
    $("sumText").textContent = total ? `${ok} of ${total} tasks approved` : "No tasks yet.";
    $("doneCard").hidden = status !== "completed";
    const early = !["employee_created", "onboarding_in_progress", "completed"].includes(status);
    $("notYet").hidden = !(early || !total);
    $("notYetText").textContent = early
      ? "Tasks appear here after HR approves your documents and creates your employee profile."
      : "HR has not assigned any tasks yet. You will get a notification as soon as they do.";
    const active = document.activeElement;
    const keep = active && active.matches && active.matches("textarea[data-note]") ? active.dataset.note : null;
    $("taskList").innerHTML = tasks.map(card).join("");
    if (keep) { const el = document.querySelector(`textarea[data-note="${keep}"]`); if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); } }
  }

  async function load(force) {
    try {
      const d = await api("/api/candidate/tasks");
      const sig = JSON.stringify(d);
      if (!force && sig === last) return;
      if (document.activeElement && document.activeElement.matches && document.activeElement.matches("textarea[data-note]") && !force) { last = sig; tasks = d.tasks; return; }
      last = sig; tasks = d.tasks; render(d.status);
    } catch (_) {}
  }

  $("taskList").addEventListener("input", (e) => {
    if (e.target.dataset.note) drafts.set(Number(e.target.dataset.note), e.target.value);
  });
  $("taskList").addEventListener("click", async (e) => {
    const pick = e.target.closest("[data-pick]"), sub = e.target.closest("[data-submit]");
    if (pick) { pickFor = Number(pick.dataset.pick); $("picker").value = ""; $("picker").click(); }
    if (sub) {
      const id = Number(sub.dataset.submit), err = document.querySelector(`[data-err="${id}"]`);
      err.textContent = ""; sub.disabled = true;
      try {
        await api(`/api/candidate/tasks/${id}/submit`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note: drafts.get(id) ?? tasks.find((t) => t.id === id)?.candidate_note ?? "" }) });
        drafts.delete(id);
        await load(true);
      } catch (ex) { err.textContent = ex.message; sub.disabled = false; }
    }
  });
  $("picker").addEventListener("change", async () => {
    const f = $("picker").files[0];
    if (!f || !pickFor) return;
    const id = pickFor, err = document.querySelector(`[data-err="${id}"]`);
    if (err) err.textContent = "Uploading...";
    try {
      await api(`/api/candidate/tasks/${id}/file`, { method: "PUT", headers: { "X-File-Name": encodeURIComponent(f.name) }, body: f });
      await load(true);
    } catch (ex) { if (err) err.textContent = ex.message; }
  });

  api("/api/auth/me").then((u) => {
    $("userName").textContent = u.full_name;
    $("avatar").textContent = u.full_name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  }).catch(() => {});
  $("logoutBtn").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    toLogin();
  });
  window.addEventListener("aarambh:notify", () => load(true));
  load(true);
  setInterval(() => load(false), 8000);
})();
