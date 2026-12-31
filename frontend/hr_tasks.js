(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const LABEL = { assigned: "To do", submitted: "Needs your review", changes_requested: "Changes requested", approved: "Approved" };
  const STATUS = { employee_created: "Profile created", onboarding_in_progress: "In progress", completed: "Completed" };
  let cands = [], selected = Number(new URLSearchParams(location.search).get("c")) || null;
  let tasks = [], lastC = "", lastT = "", tpl = null;

  async function api(url, opts = {}) {
    const r = await fetch(url, { credentials: "same-origin", cache: "no-store", ...opts });
    if (r.status === 401) { location.replace("/login.html"); throw new Error("auth"); }
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || "Something went wrong.");
    return body;
  }
  const post = (url, data) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });

  function renderCands() {
    $("candList").innerHTML = cands.length ? cands.map((c) => {
      const t = c.tasks, pct = t.total ? Math.round((t.approved / t.total) * 100) : 0;
      return `<button type="button" class="cand-item${c.id === selected ? " active" : ""}" data-id="${c.id}">
        <b>${esc(c.full_name)}</b><small>${esc(c.email)}</small>
        <span class="chip ${c.onboarding_status === "completed" ? "s-completed" : c.onboarding_status === "employee_created" ? "s-employee_created" : "s-onboarding_in_progress"}">${STATUS[c.onboarding_status]}</span>
        <small>${t.total ? `${t.approved}/${t.total} approved${t.submitted ? ` · <b style="color:var(--lime)">${t.submitted} to review</b>` : ""}` : "No tasks assigned yet"}</small>
        <div class="progress-line"><i style="width:${pct}%"></i></div></button>`;
    }).join("") : '<p class="hint">No new joiners yet. They appear here once you approve a candidate and the Odoo employee is created.</p>';
  }

  function taskCard(t) {
    let body = t.description ? `<p class="doc-help">${esc(t.description)}</p>` : "";
    if (t.candidate_note) body += `<div class="t-note"><b>Joiner's note:</b> ${esc(t.candidate_note)}</div>`;
    if (t.has_file) body += `<div class="t-note">📎 <a href="/api/hr/tasks/${t.id}/file" target="_blank" rel="noopener">${esc(t.file_name)}</a></div>`;
    if (t.hr_comment && t.status !== "submitted") body += `<div class="t-note"><b>Your comment:</b> ${esc(t.hr_comment)}</div>`;
    let actions = "";
    if (t.status === "submitted") {
      body += `<textarea data-c="${t.id}" placeholder="Comment (required if you ask for changes)" maxlength="600"></textarea>`;
      actions += `<button type="button" class="btn sm" data-ok="${t.id}">Approve</button><button type="button" class="btn ghost sm" data-no="${t.id}">Request changes</button>`;
    }
    if (t.status !== "approved") actions += `<button type="button" class="btn danger sm" data-del="${t.id}">Delete task</button>`;
    return `<article class="task is-${t.status}"><header><div><h3>${esc(t.title)}</h3>
      <div class="meta">${t.mandatory ? "Mandatory · " : ""}${t.from_odoo ? "From Odoo · " : ""}${t.requires_file ? "File required" : "Confirmation"}${t.due_date ? " · Due " + esc(t.due_date) : ""}</div></div>
      <span class="chip t-${t.status}">${LABEL[t.status]}</span></header>${body}
      <div class="t-actions">${actions}<small class="error" data-err="${t.id}"></small></div></article>`;
  }

  function renderWork() {
    const c = cands.find((x) => x.id === selected);
    $("emptyDetail").hidden = !!c; $("work").hidden = !c;
    if (!c) return;
    const ok = tasks.filter((t) => t.status === "approved").length;
    $("wName").textContent = c.full_name;
    $("wSummary").textContent = tasks.length
      ? `${ok} of ${tasks.length} tasks approved${c.onboarding_status === "completed" ? " · Onboarding complete" : ""}`
      : "No tasks assigned yet. Add the starter checklist or assign your own.";
    $("wBar").style.width = tasks.length ? Math.round((ok / tasks.length) * 100) + "%" : "0";
    const typing = document.activeElement && document.activeElement.matches && document.activeElement.matches("textarea[data-c]");
    if (!typing) $("tList").innerHTML = tasks.map(taskCard).join("");
  }

  async function loadCands() {
    const d = await api("/api/hr/onboarding/candidates");
    const sig = JSON.stringify(d.candidates);
    if (sig !== lastC) { lastC = sig; cands = d.candidates; renderCands(); }
    if (!selected && cands.length) selected = cands[0].id;
    if (selected && !cands.find((c) => c.id === selected) && cands.length) selected = cands[0].id;
  }
  async function loadTasks(force) {
    if (!selected) return renderWork();
    const d = await api(`/api/hr/candidates/${selected}/tasks`);
    const sig = selected + JSON.stringify(d.tasks);
    if (force || sig !== lastT) { lastT = sig; tasks = d.tasks; renderWork(); }
  }
  const tplBadge = (t) => `${t.mandatory ? '<span class="chip s-document_pending">Mandatory</span> ' : '<span class="chip step-next">Optional</span> '}${t.requires_file ? '<span class="chip s-hr_review_pending">File required</span>' : ""}`;
  function renderTpl() {
    const box = $("tplList");
    if (!tpl) return;
    if (tpl.error) { box.innerHTML = `<p class="report-error">${esc(tpl.error)}</p>`; $("tplMand").disabled = $("tplSel").disabled = true; return; }
    $("tplMand").disabled = !tpl.templates.some((t) => t.mandatory && !t.assigned);
    $("tplSel").disabled = false;
    const keep = new Set([...box.querySelectorAll("input:checked")].map((i) => Number(i.value)));
    box.innerHTML = tpl.templates.length ? tpl.templates.map((t) => `
      <label class="check" style="padding:10px 0;border-bottom:1px solid var(--line);align-items:center">
        <input type="checkbox" value="${t.id}" ${t.assigned ? "disabled" : ""} ${keep.has(t.id) ? "checked" : ""}>
        <span><b>${esc(t.title)}</b> ${tplBadge(t)} ${t.assigned ? '<span class="chip t-approved">Assigned</span>' : ""}
        ${t.description ? `<small class="note" style="display:block;font-weight:500">${esc(t.description)}</small>` : ""}</span>
      </label>`).join("") : '<p class="hint">No tasks in the Odoo template project yet. Add tasks in Odoo, or assign a custom task below.</p>';
    const w = $("mandWarn"), miss = tpl.missing_mandatory || [];
    w.hidden = !miss.length;
    w.innerHTML = miss.length ? `<span>⚠</span><span><b>${miss.length} mandatory task${miss.length > 1 ? "s" : ""} not assigned yet:</b> ${miss.map(esc).join(", ")}. Onboarding cannot complete until they are assigned and approved.</span>` : "";
  }
  async function loadTpl() {
    if (!selected) return;
    try { tpl = await api(`/api/hr/candidates/${selected}/task-templates`); }
    catch (ex) { tpl = { error: ex.message }; }
    renderTpl();
  }
  async function assignOdoo(body) {
    $("tplErr").textContent = "";
    try { await post(`/api/hr/candidates/${selected}/tasks/from-odoo`, { ...body, due_date: $("tplDue").value || null }); await refresh(true); }
    catch (ex) { $("tplErr").textContent = ex.message; }
  }
  $("tplMand").addEventListener("click", () => assignOdoo({ mandatory_only: true }));
  $("tplSel").addEventListener("click", () => {
    const ids = [...$("tplList").querySelectorAll("input:checked")].map((i) => Number(i.value));
    if (!ids.length) { $("tplErr").textContent = "Tick at least one task."; return; }
    assignOdoo({ template_ids: ids });
  });
  (() => { const d = new Date(); d.setDate(d.getDate() + 7); $("tplDue").value = d.toISOString().slice(0, 10); })();

  async function refresh(force) { try { await loadCands(); renderCands(); await loadTasks(force); if (force || !tpl) await loadTpl(); } catch (_) {} }

  $("candList").addEventListener("click", (e) => {
    const b = e.target.closest("[data-id]"); if (!b) return;
    selected = Number(b.dataset.id); history.replaceState(null, "", "?c=" + selected);
    tasks = []; lastT = ""; tpl = null; $("tplList").innerHTML = '<p class="hint">Loading from Odoo...</p>'; refresh(true);
  });

  $("addForm").addEventListener("submit", async (e) => {
    e.preventDefault(); $("addErr").textContent = "";
    try {
      await post(`/api/hr/candidates/${selected}/tasks`, { title: $("tTitle").value, description: $("tDesc").value, due_date: $("tDue").value || null, requires_file: $("tFile").checked });
      $("addForm").reset(); await refresh(true);
    } catch (ex) { $("addErr").textContent = ex.message; }
  });
  $("tList").addEventListener("click", async (e) => {
    const ok = e.target.closest("[data-ok]"), no = e.target.closest("[data-no]"), del = e.target.closest("[data-del]");
    const id = Number((ok || no || del || {}).dataset?.ok || (no || {}).dataset?.no || (del || {}).dataset?.del);
    if (!id) return;
    const err = document.querySelector(`[data-err="${id}"]`);
    err.textContent = "";
    try {
      if (del) { if (!confirm("Delete this task?")) return; await api(`/api/hr/tasks/${id}`, { method: "DELETE" }); }
      else {
        const comment = document.querySelector(`textarea[data-c="${id}"]`)?.value || "";
        await post(`/api/hr/tasks/${id}/review`, { approve: !!ok, comment });
      }
      await refresh(true);
    } catch (ex) { err.textContent = ex.message; }
  });

  api("/api/auth/me").then((u) => {
    $("userName").textContent = u.full_name || "HR";
    $("avatar").textContent = (u.full_name || "HR").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  }).catch(() => {});
  $("logoutBtn").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    location.replace("/login.html");
  });
  window.addEventListener("aarambh:notify", () => refresh(true));
  refresh(true);
  setInterval(() => refresh(false), 8000);
})();