(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  const STEPS = [
    { key: "account", title: "Create your account", desc: "Your Aarambh account is ready." },
    { key: "register", title: "Fill in your registration details", desc: "Personal, contact, identity, bank and education details, plus your DPDP consent.", yourTurn: true, href: "register.html", cta: "Open the form" },
    { key: "documents", title: "Upload your documents", desc: "Aadhaar, PAN and education certificates. They are read automatically and checked against your details.", yourTurn: true, href: "documents.html", cta: "Open document upload" },
    { key: "verify", title: "Verification", desc: "Your details and documents are validated and reviewed by the HR team." },
    { key: "profile", title: "Employee profile created", desc: "HR confirms your department, designation, joining date and reporting manager." },
    { key: "tasks", title: "Onboarding tasks", desc: "HR assigns your joining tasks. Complete and submit each one for HR approval.", yourTurn: true, href: "tasks.html", cta: "Open my tasks" },
    { key: "complete", title: "Onboarding complete", desc: "You are all set for your first day." },
  ];
  // How many steps are finished for each status
  const DONE = {
    registration_pending: 1, document_pending: 2, hr_review_pending: 3, rejected: 3, approved: 4,
    employee_created: 5, onboarding_in_progress: 5, completed: 7,
  };
  const HERO = {
    registration_pending: ["Let's get you onboarded", "Complete your registration so we can set up your employee profile.", ["Continue registration →", "register.html"], ["Upload documents", "documents.html"]],
    document_pending: ["Next, upload your documents", "Your details are in. Upload your documents so we can verify them.", ["Upload documents →", "documents.html"], ["Review my details", "register.html"]],
    hr_review_pending: ["Verification in progress", "Your documents are being checked. The HR team will review them shortly.", ["View my documents", "documents.html"], ["Review my details", "register.html"]],
    rejected: ["Your application needs attention", "HR could not approve your application. See the reason below and contact HR.", null, null],
    approved: ["You are approved", "We are creating your employee profile now.", null, null],
    employee_created: ["Your employee profile is ready", "HR is preparing your onboarding tasks. You will be notified as soon as they are assigned.", ["Open my tasks →", "tasks.html"], null],
    onboarding_in_progress: ["Onboarding is under way", "Complete the tasks HR assigned to you and submit them for approval.", ["Open my tasks →", "tasks.html"], null],
    completed: ["You are all set", "Your onboarding is complete and every task is approved. We look forward to seeing you.", null, null],
  };

  let last = "", open = null;
  let state = null;

  function detail(step, st, ov) {
    const a = ov.assignment, t = ov.tasks;
    if (step.key === "verify") {
      if (st === "rejected") return `<div class="step-detail"><b>Not approved.</b> ${esc(ov.rejection_reason || "Please contact HR.")}</div>`;
      if (DONE[st] >= 4) return '<div class="step-detail">Your details and documents were verified and approved by HR.</div>';
      if (st === "hr_review_pending") return '<div class="step-detail">Your documents are submitted. HR is validating and reviewing them. We will notify you the moment a decision is made.</div>';
      return '<div class="step-detail">Verification starts after you register and upload your documents.</div>';
    }
    if (step.key === "profile") {
      if (a && DONE[st] >= 5) return `<div class="step-detail"><dl>
        <dt>Position</dt><dd>${esc(a.job_name)}</dd><dt>Department</dt><dd>${esc(a.department_name)}</dd>
        <dt>Reporting manager</dt><dd>${esc(a.manager_name || "-")}</dd><dt>Work location</dt><dd>${esc(a.work_location || "-")}</dd>
        <dt>Joining date</dt><dd>${esc(a.joining_date || "-")}</dd></dl></div>`;
      if (DONE[st] >= 4) return '<div class="step-detail">HR is creating your employee profile now.</div>';
      return '<div class="step-detail">Your employee profile is created after HR approves your documents.</div>';
    }
    if (step.key === "complete") {
      return st === "completed"
        ? '<div class="step-detail"><b>Onboarding complete.</b> All your tasks are approved. See you on your first day!</div>'
        : `<div class="step-detail">This turns green when HR has approved all of your tasks${t.total ? ` (${t.approved} of ${t.total} approved so far)` : ""}.</div>`;
    }
    return "";
  }

  function tasksLine(st, t) {
    if (DONE[st] < 5) return "";
    if (!t.total) return '<div class="step-detail">Waiting for HR to assign your tasks. You will get a notification.</div>';
    const pct = Math.round((t.approved / t.total) * 100);
    const bits = [`${t.approved} of ${t.total} approved`];
    if (t.open) bits.push(`${t.open} for you to do`);
    if (t.submitted) bits.push(`${t.submitted} waiting for HR`);
    return `<div class="step-detail">${bits.join(" · ")}<div class="progress-line"><i style="width:${pct}%"></i></div></div>`;
  }

  function render() {
    const { user, ov } = state;
    const status = user.onboarding_status in DONE ? user.onboarding_status : "registration_pending";
    const done = DONE[status];
    const pct = Math.round((done / STEPS.length) * 100);
    const first = user.full_name.split(" ")[0];
    const h = new Date().getHours();
    const part = h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";

    $("userName").textContent = user.full_name;
    $("avatar").textContent = user.full_name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
    $("greet").textContent = `${part}, ${first}`;
    const hero = HERO[status];
    $("heroTitle").textContent = hero[0];
    $("heroText").textContent = hero[1];
    const c1 = $("ctaBtn"), c2 = $("ctaBtn2");
    c1.hidden = !hero[2]; c2.hidden = !hero[3];
    if (hero[2]) { c1.textContent = hero[2][0]; c1.href = hero[2][1]; }
    if (hero[3]) { c2.textContent = hero[3][0]; c2.href = hero[3][1]; }
    $("rejectNote").hidden = status !== "rejected";
    $("rejectNote").textContent = status === "rejected" ? `Reason: ${ov.rejection_reason || "Please contact HR."}` : "";
    $("pct").textContent = pct + "%";
    const C = 351.86;
    requestAnimationFrame(() => { $("ringBar").style.strokeDashoffset = String(C * (1 - pct / 100)); });
    document.querySelector(".hero").classList.toggle("all-green", status === "completed");

    $("journey").innerHTML = STEPS.map((s, i) => {
      let stt = i < done ? "done" : i === done ? "current" : "upcoming";
      let chip =
        stt === "done" ? '<span class="chip step-done">Completed</span>'
        : stt === "current" ? `<span class="chip step-now">${s.yourTurn ? "Your turn" : "In progress"}</span>`
        : '<span class="chip step-next">Upcoming</span>';
      if (status === "rejected" && s.key === "verify") { stt = "current"; chip = '<span class="chip s-document_pending">Needs attention</span>'; }
      // step 6 is "your turn" only once HR has assigned something
      if (s.key === "tasks" && stt === "current") {
        chip = `<span class="chip step-now">${ov.tasks.total ? (ov.tasks.open ? "Your turn" : "With HR") : "Waiting for HR"}</span>`;
      }
      const unlocked = s.href && (s.key !== "tasks" || DONE[status] >= 5);
      const hasDetail = ["verify", "profile", "complete"].includes(s.key);
      const clickable = unlocked || hasDetail || (s.href && !unlocked) ;
      const isOpen = open === s.key;
      let extra = "";
      if (s.key === "tasks") extra = tasksLine(status, ov.tasks);
      if (hasDetail && isOpen) extra += detail(s, status, ov);
      if (s.href && isOpen && !unlocked) extra += '<div class="step-detail">This step opens after HR creates your employee profile.</div>';
      if (unlocked) extra += `<a class="step-go" href="${s.href}">${s.cta} →</a>`;
      return `<li class="${stt}${clickable ? " clickable" : ""}${s.href && !unlocked ? " locked" : ""}" data-key="${s.key}" ${s.href && unlocked ? `data-href="${s.href}"` : ""}>
        <span class="marker">${stt === "done" ? "✓" : i + 1}</span>
        <div><h3>${s.title}</h3><p>${s.desc}</p>${extra}</div>${chip}</li>`;
    }).join("");
  }

  async function load(force) {
    try {
      const [meR, ovR] = await Promise.all([
        fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" }),
        fetch("/api/candidate/overview", { credentials: "same-origin", cache: "no-store" }),
      ]);
      if (meR.status === 401) return location.replace("/login.html");
      const user = await meR.json();
      const ov = ovR.ok ? await ovR.json() : { status: user.onboarding_status, tasks: { total: 0, approved: 0, submitted: 0, open: 0 }, assignment: null };
      const sig = JSON.stringify([user, ov]);
      if (force || sig !== last) { last = sig; state = { user, ov }; render(); }
    } catch (_) { /* keep the last view; retry on the next tick */ }
  }

  $("journey").addEventListener("click", (e) => {
    if (e.target.closest("a")) return;
    const li = e.target.closest("li[data-key]");
    if (!li) return;
    if (li.dataset.href) return (location.href = li.dataset.href);
    open = open === li.dataset.key ? null : li.dataset.key;
    render();
  });

  window.addEventListener("aarambh:notify", () => load());
  load(true);
  setInterval(load, 8000);

  $("logoutBtn").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    location.replace("/login.html");
  });
})();
