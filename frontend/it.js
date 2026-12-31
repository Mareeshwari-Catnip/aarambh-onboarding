(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const pretty = (s) => String(s || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  let timer = null, filled = false;

  async function api(url) {
    const r = await fetch(url, { credentials: "same-origin", cache: "no-store" });
    if (r.status === 401) { location.replace("/login.html"); throw new Error("auth"); }
    const b = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(b.detail || "Something went wrong.");
    return b;
  }
  const vals = () => Object.fromEntries([...$("filters").elements].filter((e) => e.name && e.value.trim()).map((e) => [e.name, e.value.trim()]));
  const qs = (x) => new URLSearchParams({ ...vals(), ...x }).toString();
  const say = (t, bad) => { $("msg").textContent = t; $("msg").style.color = bad ? "#ff8a80" : ""; };

  async function load() {
    try {
      const d = await api("/api/it/progress?" + qs());
      if (!filled) {
        $("filters").elements.status.insertAdjacentHTML("beforeend", d.statuses.map((s) => `<option value="${s}">${esc(pretty(s))}</option>`).join(""));
        $("filters").elements.project.insertAdjacentHTML("beforeend", d.projects.map((p) => `<option>${esc(p)}</option>`).join(""));
        filled = true;
      }
      $("kpis").innerHTML = [["total", "Total joiners"], ["in_progress", "In onboarding"], ["completed", "Completed"], ["waiting_review", "Tasks waiting for HR review"]]
        .map(([k, t]) => `<div class="kpi k1"><div><b>${d.kpi[k] || 0}</b><span>${t}</span></div></div>`).join("");
      $("count").textContent = `${d.total} joiner${d.total === 1 ? "" : "s"}`;
      $("tbody").innerHTML = d.rows.length ? d.rows.map((r) => `<tr data-id="${r.id}">
        <td><b>${esc(r.candidate_name)}</b><br><small class="hint">${esc(r.position || "")}</small></td><td>${esc(r.project || "-")}</td>
        <td><span class="chip">${esc(pretty(r.status))}</span></td>
        <td>${r.tasks_approved}/${r.tasks_total} approved${r.tasks_submitted ? `<br><small class="hint">${r.tasks_submitted} waiting for HR</small>` : ""}</td>
        <td style="min-width:130px"><div style="background:#2c2c2c;border-radius:99px;height:8px"><div style="width:${r.percent}%;background:#5fd64c;height:8px;border-radius:99px"></div></div><small class="hint">${r.percent}%</small></td>
        <td>${esc(r.last_update || "-")}</td>
        <td>${r.tasks_total ? `<button type="button" class="btn ghost sm" data-view="${r.id}">Tasks</button>` : ""}</td></tr>`).join("")
        : `<tr><td colspan="7" class="hint" style="padding:18px">No joiners match these filters.</td></tr>`;
    } catch (ex) { if (ex.message !== "auth") say(ex.message, true); }
  }
  $("tbody").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-view]"); if (!b) return;
    const row = b.closest("tr"), next = row.nextElementSibling;
    if (next && next.classList.contains("sub")) { next.remove(); return; }
    try {
      const d = await api(`/api/it/candidates/${b.dataset.view}/tasks`);
      const tr = document.createElement("tr"); tr.className = "sub";
      tr.innerHTML = `<td colspan="7" style="background:#232323"><table style="min-width:0"><thead><tr><th>Task</th><th>Mandatory</th><th>Status</th><th>Due</th><th>Approved on</th></tr></thead><tbody>${d.tasks.map((t) =>
        `<tr><td>${esc(t.title)}</td><td>${t.mandatory ? "Yes" : "No"}</td><td>${esc(pretty(t.status))}</td><td>${esc(t.due_date || "-")}</td><td>${esc(String(t.reviewed_at || "-").slice(0, 16).replace("T", " "))}</td></tr>`).join("")}</tbody></table></td>`;
      row.after(tr);
    } catch (ex) { say(ex.message, true); }
  });
  const schedule = () => { clearTimeout(timer); timer = setTimeout(load, 300); };
  $("filters").addEventListener("input", schedule);
  $("filters").addEventListener("change", schedule);
  $("filters").addEventListener("submit", (e) => e.preventDefault());
  $("clear").onclick = () => { [...$("filters").elements].forEach((x) => { if (x.name) x.value = ""; }); load(); };
  $("expCsv").onclick = () => { location.href = "/api/it/progress?" + qs({ format: "csv" }); };
  $("expXlsx").onclick = () => { location.href = "/api/it/progress?" + qs({ format: "xlsx" }); };
  api("/api/auth/me").then((u) => {
    $("userName").textContent = u.full_name || "IT";
    $("avatar").textContent = (u.full_name || "IT").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  }).catch(() => {});
  $("logoutBtn").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    location.replace("/login.html");
  });
  load(); setInterval(load, 30000);
})();
