/* HR approval panel: confirm Work Location and Joining Date, approve, and
   create the Odoo employee. Opened from hr.js when a validation report is shown.
   Job, department and manager are shown read-only; the server re-reads them from Odoo. */
(function () {
  "use strict";

  const panel = document.getElementById("approvalPanel");
  if (!panel) return;

  const css = document.createElement("style");
  css.textContent = `
    #approvalPanel .ap-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; margin:14px 0; }
    #approvalPanel .ap-item label { display:block; font-size:12px; font-weight:700; color:#9aa39a; margin-bottom:5px; }
    #approvalPanel .ap-ro { padding:10px 12px; border:1px solid #2f3d2d; border-radius:10px; background:#1a1a1a; font-size:14px; }
    #approvalPanel select, #approvalPanel input[type=date] { width:100%; padding:10px 12px; border:1px solid #34402f; border-radius:10px; font:inherit; background:#1a1a1a;color:#f2f4f0; }
    #approvalPanel .ap-check { display:flex; gap:8px; align-items:flex-start; font-size:13px; margin:10px 0 14px; }
    #approvalPanel .ap-msg { margin-top:12px; padding:10px 12px; border-radius:8px; font-size:13px; }
    #approvalPanel .ap-ok { color:#7fe86c; background:#1f3a1c; }
    #approvalPanel .ap-err { color:#ff9a9a; background:#2d1b1b; }
  `;
  document.head.appendChild(css);

  let locationsCache = null;

  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function api(url, options) {
    const r = await fetch(url, { credentials: "same-origin", ...(options || {}) });
    let data = {};
    try { data = await r.json(); } catch (_) {}
    if (!r.ok) {
      const why = data.readiness && data.readiness.reason ? " " + data.readiness.reason : "";
      const err = new Error((data.detail || "Request failed.") + why);
      err.data = data;
      throw err;
    }
    return data;
  }

  function todayISO() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  }

  function message(text, ok) {
    const box = panel.querySelector("#apMsg");
    if (!box) return;
    box.className = "ap-msg " + (ok ? "ap-ok" : "ap-err");
    box.textContent = text;
  }

  async function open(candidate) {
    if (!candidate || candidate.sample) { panel.hidden = true; return; }

    const status = candidate.status;
    if (status !== "hr_review_pending" && status !== "approved") {
      panel.hidden = false;
      panel.innerHTML = `<h2>Approval and assignment</h2>
        <p class="report-note">${esc(candidate.name)} is not waiting for approval yet. Approval opens when the status is "HR review pending".</p>`;
      return;
    }

    panel.hidden = false;
    panel.innerHTML = `<p class="report-empty">Loading assignment details…</p>`;

    let assignment, locations;
    try {
      [assignment, locations] = await Promise.all([
        api(`/api/hr/candidates/${encodeURIComponent(candidate.id)}/assignment`),
        locationsCache ? Promise.resolve({ locations: locationsCache }) : api("/api/hr/work-locations"),
      ]);
      locationsCache = locations.locations;
    } catch (err) {
      panel.innerHTML = `<h2>Approval and assignment</h2><p class="report-error">${esc(err.message)}</p>`;
      return;
    }
        let projectOptions = "";
    try {
      const pj = await api("/api/hr/projects");
      const cur = (await api(`/api/hr/candidates/${encodeURIComponent(candidate.id)}/project`)).project || "";
      projectOptions = pj.projects.map((n) => `<option value="${esc(n)}" ${n.toLowerCase() === cur.toLowerCase() ? "selected" : ""}>${esc(n)}</option>`).join("");
    } catch (_) { /* projects are optional; approval still works */ }
    const confirmed = Boolean(assignment.confirmed_at);
    const validation = assignment.validation || { fresh: true, changes: [] };
    const stale = !validation.fresh;
    const staleBox = stale
      ? `<div class="ap-msg ap-err"><b>Documents changed after the last validation.</b><br>${
          (validation.changes || []).map(esc).join("<br>")}<br>Run <b>Validate documents</b> again from the candidate list, then approve.</div>`
      : "";

    if (status === "approved") {
      panel.innerHTML = `
        <h2>Approved: create Odoo employee</h2>
        <p class="report-note">${esc(candidate.name)} is approved${confirmed ? "" : ", but HR has not confirmed location and joining date"}.</p>
        <div class="ap-grid">
          <div class="ap-item"><label>Position</label><div class="ap-ro">${esc(assignment.job_name)}</div></div>
          <div class="ap-item"><label>Department</label><div class="ap-ro">${esc(assignment.department_name)}</div></div>
          <div class="ap-item"><label>Reporting manager</label><div class="ap-ro">${esc(assignment.manager_name)}</div></div>
          <div class="ap-item"><label>Work location</label><div class="ap-ro">${esc(assignment.work_location || "-")}</div></div>
          <div class="ap-item"><label>Joining date</label><div class="ap-ro">${esc(assignment.joining_date || "-")}</div></div>
        </div>
        <button type="button" class="action-btn" id="apCreate" ${confirmed ? "" : "disabled"}>Create employee in Odoo</button>
        <div id="apMsg"></div>`;
      panel.querySelector("#apCreate").addEventListener("click", async (e) => {
        e.target.disabled = true;
        try {
          const res = await api(`/api/hr/candidates/${encodeURIComponent(candidate.id)}/create-employee`, { method: "POST" });
          message(`${res.message} Odoo employee ID: ${res.odoo_employee_id}.`, true);
          setTimeout(() => location.reload(), 1800);
        } catch (err) {
          message(err.message, false);
          e.target.disabled = false;
        }
      });
      return;
    }

    const options = locations.locations.map((l) =>
      `<option value="${esc(l.id)}" ${l.id === assignment.work_location_id ? "selected" : ""}>${esc(l.name)}</option>`).join("");

    panel.innerHTML = `
      <h2>Approve and assign: ${esc(candidate.name)}</h2>
      ${staleBox}
      <p class="report-note">Position was chosen by the candidate. Department and reporting manager are assigned automatically from Odoo and re-checked when you approve.</p>
      <div class="ap-grid">
        <div class="ap-item"><label>Position</label><div class="ap-ro">${esc(assignment.job_name)}</div></div>
        <div class="ap-item"><label>Department (automatic)</label><div class="ap-ro">${esc(assignment.department_name)}</div></div>
        <div class="ap-item"><label>Reporting manager (automatic)</label><div class="ap-ro">${esc(assignment.manager_name)}</div></div>
        <div class="ap-item"><label for="apLocation">Work location *</label>
          <select id="apLocation"><option value="">Select</option>${options}</select></div>
                  <div class="ap-item"><label for="apProject">Project</label>
          <select id="apProject"><option value="">No project (mandatory tasks only)</option>${projectOptions}</select></div>
        <div class="ap-item"><label for="apDate">Joining date *</label>
          <input id="apDate" type="date" min="${todayISO()}" value="${esc(assignment.joining_date || "")}"></div>
      </div>
      ${locations.locations.length ? "" : '<p class="report-error">No Bengaluru, Chennai, Mumbai or Pune work location found in Odoo. Add them under Employees > Configuration > Work Locations.</p>'}
      <label class="ap-check"><input type="checkbox" id="apReviewed">
        <span>I have checked the original documents and resolved any discrepancies in the validation report.</span></label>
      <button type="button" class="action-btn" id="apApprove" ${stale ? "disabled" : ""}>Approve and create employee</button>
      <div id="apMsg"></div>`;

    panel.querySelector("#apApprove").addEventListener("click", async (e) => {
      const locationId = Number(panel.querySelector("#apLocation").value);
      const joiningDate = panel.querySelector("#apDate").value;

      if (!locationId) return message("Please select a work location.", false);
      if (!joiningDate) return message("Please confirm the joining date.", false);
      if (joiningDate < todayISO()) return message("Joining date cannot be in the past.", false);
      if (!panel.querySelector("#apReviewed").checked) return message("Please confirm you reviewed the documents.", false);

      e.target.disabled = true;
      message("Approving…", true);
      try {
        const res = await api(`/api/hr/candidates/${encodeURIComponent(candidate.id)}/approve`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ work_location_id: locationId, joining_date: joiningDate, create_employee: true, project: panel.querySelector("#apProject").value || null }),
        });
        if (res.employee_error) {
          message(`${res.message} ${res.employee_error}`, false);
        } else {
          const id = res.employee && res.employee.odoo_employee_id;
          const ob = res.onboarding;
          const obText = ob ? ` ${ob.tasks_created} onboarding task(s) created in Odoo.${(ob.warnings || []).length ? " " + ob.warnings.join(" ") : ""}` : "";
          const obErr = res.onboarding_error ? ` Onboarding checklist: ${res.onboarding_error}` : "";
          message(`${res.message}${id ? " Odoo employee ID: " + id + "." : ""}${obText}${obErr}`, !res.onboarding_error);
        }
        setTimeout(() => location.reload(), 2200);
      } catch (err) {
        message(err.message, false);
        e.target.disabled = false;
      }
    });
  }


  // ---------- Onboarding checklist panel (steps 6 and 7) ----------
  const STATUS_LABEL = { done: "Done", cancelled: "Cancelled", pending: "Pending", unknown: "Not known" };

  async function showOnboarding(candidateId) {
    panel.hidden = false;
    panel.innerHTML = `<p class="report-empty">Loading onboarding tasks…</p>`;
    panel.scrollIntoView({ behavior: "smooth", block: "start" });

    let data;
    try {
      data = await api(`/api/hr/candidates/${encodeURIComponent(candidateId)}/onboarding`);
    } catch (err) {
      panel.innerHTML = `<h2>Onboarding tasks</h2><p class="report-error">${esc(err.message)}</p>`;
      return;
    }

    const rows = data.tasks.map((t) => `
      <tr><td>${esc(t.team)}</td><td>${esc(t.title)}</td><td>${esc(t.due_date)}</td>
          <td>${esc(STATUS_LABEL[t.status] || t.status)}</td><td>${esc(t.assignee)}</td></tr>`).join("");

    const notes = data.notifications.map((n) =>
      `<li>${esc(n.team)} ${esc(n.channel)}: ${esc(n.status)} (${esc(n.detail)})</li>`).join("");

    panel.innerHTML = `
      <h2>Onboarding tasks: ${esc(data.candidate)}</h2>
      <p class="report-note">${data.total ? `${data.done} of ${data.total} tasks done.` : "No checklist has been created yet."}
        ${data.live ? "" : "Odoo could not be reached, so task status is not shown."}
        ${data.all_done ? " All onboarding tasks are complete." : ""}</p>
      ${data.total ? `<div style="overflow-x:auto"><table class="validation-table"><thead><tr>
        <th>Team</th><th>Task</th><th>Due</th><th>Status</th><th>Assigned</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
      ${notes ? `<p class="report-note"><b>Notifications</b></p><ul>${notes}</ul>` : ""}
      <button type="button" class="action-btn" id="obStart">${data.total ? "Create any missing tasks" : "Create onboarding checklist"}</button>
      <button type="button" class="action-btn" id="obRefresh">Refresh</button>
      ${data.total ? `<a class="action-btn" style="text-decoration:none;display:inline-block" target="_blank" rel="noopener"
         href="/api/hr/candidates/${encodeURIComponent(candidateId)}/onboarding/report">Completion report</a>` : ""}
      <a class="action-btn" style="text-decoration:none;display:inline-block" href="/api/hr/reports/onboarding.csv">All employees (CSV)</a>
      <div id="apMsg"></div>`;

    panel.querySelector("#obRefresh").addEventListener("click", () => showOnboarding(candidateId));
    panel.querySelector("#obStart").addEventListener("click", async (e) => {
      e.target.disabled = true;
      message("Creating tasks in Odoo…", true);
      try {
        const res = await api(`/api/hr/candidates/${encodeURIComponent(candidateId)}/onboarding/start`, { method: "POST" });
        const warn = res.warnings && res.warnings.length ? " " + res.warnings.join(" ") : "";
        message(`${res.tasks_created} task(s) created, ${res.tasks_existing} already existed.${warn}`, !warn);
        setTimeout(() => showOnboarding(candidateId), 2500);
      } catch (err) {
        message(err.message, false);
        e.target.disabled = false;
      }
    });
  }

  document.addEventListener("click", (event) => {
    const button = event.target.closest(".onboarding-btn");
    if (button) location.href = `/hr_tasks.html?c=${encodeURIComponent(button.dataset.id)}`;
  });

  window.AarambhApproval = { open, showOnboarding };
})();
