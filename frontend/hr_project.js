(() => {
  "use strict";
  // Adds a "Project and automatic task assignment" card to the Onboarding tasks page.
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const work = $("work"), list = $("candList");
  if (!work || !list) return;
  const first = work.querySelector(".card");
  const card = document.createElement("div");
  card.className = "card";
  card.innerHTML = `<h2><i>R</i> Project and automatic task assignment</h2>
    <p class="hint">Pick the project this joiner works on. The task bot gives them every Mandatory task plus the Odoo tasks tagged with that project.</p>
    <div class="actions" style="align-items:flex-end;gap:12px;flex-wrap:wrap">
      <div class="field" style="min-width:210px"><label for="pjSel">Project</label><select id="pjSel"><option value="">Loading...</option></select></div>
      <div class="field" style="max-width:180px"><label for="pjDue">Due date</label><input id="pjDue" type="date"></div>
      <button type="button" class="btn" id="pjRun">Assign tasks by project (RPA)</button>
      <button type="button" class="btn ghost" id="pjReport" hidden>Re-send completion report</button>
    </div>
    <p class="hint" id="pjMsg" style="margin-top:10px"></p>`;
  first.insertAdjacentElement("afterend", card);

  let cid = null, projects = [];
  async function api(url, opts = {}) {
    const r = await fetch(url, { credentials: "same-origin", cache: "no-store", ...opts });
    if (r.status === 401) { location.replace("/login.html"); throw new Error("auth"); }
    const b = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(b.detail || "Something went wrong.");
    return b;
  }
  const send = (method, url, data) => api(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
  const msg = (t, bad) => { const m = $("pjMsg"); m.textContent = t; m.style.color = bad ? "#ff8a80" : ""; };

  async function loadFor(id) {
    cid = id; msg("");
    if (!id) return;
    try {
      const [p, cur] = await Promise.all([projects.length ? { projects, error: "" } : api("/api/hr/projects"), api(`/api/hr/candidates/${id}/project`)]);
      projects = p.projects;
      const names = cur.project && !projects.some((x) => x.toLowerCase() === cur.project.toLowerCase()) ? [...projects, cur.project] : projects;
      $("pjSel").innerHTML = `<option value="">Select project</option>` + names.map((n) =>
        `<option value="${esc(n)}" ${n.toLowerCase() === (cur.project || "").toLowerCase() ? "selected" : ""}>${esc(n)}</option>`).join("");
      if (p.error) msg(p.error, true);
      else if (!names.length) msg("No project tags found. In Odoo, add a tag with the project name (e.g. Project-Alpha) to tasks in 'New Joiner Task Templates'.", true);
    } catch (ex) { if (ex.message !== "auth") msg(ex.message, true); }
  }
  $("pjRun").addEventListener("click", async () => {
    const project = $("pjSel").value;
    if (!project) return msg("Select a project first.", true);
    $("pjRun").disabled = true; msg("Task bot is running...");
    try {
      await send("PUT", `/api/hr/candidates/${cid}/project`, { project });
      const r = await send("POST", `/api/hr/candidates/${cid}/tasks/by-project`, { due_date: $("pjDue").value || null });
      msg(`${r.bot || "Bot"}: ${r.message}`);
      window.dispatchEvent(new Event("aarambh:notify"));
    } catch (ex) { msg(ex.message, true); }
    $("pjRun").disabled = false;
  });
  $("pjReport").addEventListener("click", async () => {
    $("pjReport").disabled = true; msg("Sending the completion report...");
    try { const r = await send("POST", `/api/hr/candidates/${cid}/completion-report`, {}); msg(r.status === "sent" ? "Completion report sent to the candidate, HR and IT." : `Report not sent (${r.status}). Check SMTP settings.`, r.status !== "sent"); }
    catch (ex) { msg(ex.message, true); }
    $("pjReport").disabled = false;
  });
  $("pjSel").addEventListener("change", async () => {
    if (cid && $("pjSel").value) { try { await send("PUT", `/api/hr/candidates/${cid}/project`, { project: $("pjSel").value }); msg("Project saved."); } catch (ex) { msg(ex.message, true); } }
  });
  const sync = () => { const a = list.querySelector(".cand-item.active"); const id = a ? Number(a.dataset.id) : null; if (id !== cid) loadFor(id); };
  new MutationObserver(sync).observe(list, { childList: true, subtree: true, attributes: true });
  sync();
})();