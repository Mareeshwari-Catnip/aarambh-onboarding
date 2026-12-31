(() => {
  "use strict";

  const page = document.body.dataset.page; // "login" or "signup"
  const form = document.getElementById("authForm");
  const alertBox = document.getElementById("alert");
  const submitBtn = document.getElementById("submitBtn");

  // If the visitor is already signed in, go straight to the registration form
  fetch("/api/auth/me", { credentials: "same-origin" })
    .then((r) => { if (r.ok) location.replace("/"); })
    .catch(() => {});

  // ---------- validation ----------
  const normMobile = (v) => {
    const s = v.replace(/[\s-]/g, "").replace(/^(\+91|91|0)(?=\d{10}$)/, "");
    return /^[6-9]\d{9}$/.test(s) ? s : "";
  };
  const pwChecks = (v) => ({
    len: v.length >= 8 && v.length <= 128,
    upper: /[A-Z]/.test(v),
    lower: /[a-z]/.test(v),
    digit: /\d/.test(v),
    special: /[^A-Za-z0-9]/.test(v),
  });

  const RULES = {
    name: (v) => (/^\p{L}[\p{L} .'-]{1,49}$/u.test(v) ? "" : "Use letters only (2 to 50 characters)."),
    email: (v) => (/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v) ? "" : "Enter a valid email address."),
    mobile: (v) => (normMobile(v) ? "" : "Enter a valid 10-digit mobile number starting with 6 to 9."),
    password: (v) => (Object.values(pwChecks(v)).every(Boolean) ? "" : "Password does not meet all the rules below."),
    confirm: (v) => (v === document.getElementById("password").value ? "" : "Passwords do not match."),
  };

  function validateField(el) {
    const value = el.type === "password" ? el.value : el.value.trim();
    let msg = "";
    if (el.required && value === "") msg = "This field is required.";
    else if (value !== "" && RULES[el.dataset.validate]) msg = RULES[el.dataset.validate](value);
    el.setAttribute("aria-invalid", msg ? "true" : "false");
    el.closest(".field").querySelector(".error").textContent = msg;
    return !msg;
  }

  form.addEventListener("focusout", (e) => { if (e.target.matches("input")) validateField(e.target); });
  form.addEventListener("input", (e) => {
    const el = e.target;
    if (el.getAttribute("aria-invalid") === "true") validateField(el);
    if (el.id === "password") {
      updateRuleList();
      const c = document.getElementById("confirm");
      if (c && c.value) validateField(c);
    }
  });

  function updateRuleList() {
    const list = document.getElementById("pwRules");
    if (!list) return;
    const res = pwChecks(document.getElementById("password").value);
    list.querySelectorAll("li").forEach((li) => li.classList.toggle("ok", !!res[li.dataset.rule]));
  }

  // Show / hide password
  document.querySelectorAll(".pw-toggle").forEach((btn) =>
    btn.addEventListener("click", () => {
      const input = document.getElementById(btn.dataset.target);
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.textContent = show ? "Hide" : "Show";
    })
  );

  // ---------- role tabs (login page only) ----------
  let role = "candidate";
  const seg = document.querySelector(".seg");
  if (seg) {
    seg.addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-role]");
      if (!btn) return;
      role = btn.dataset.role;
      seg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
      const hr = role === "hr" || role === "it";
      submitBtn.textContent = { hr: "Sign in as HR", it: "Sign in as IT team" }[role] || "Sign in as Candidate";
      document.getElementById("footCandidate").hidden = hr;
      document.getElementById("footHr").hidden = !hr;
      alertBox.hidden = true;
    });
  }

  // ---------- submit ----------
  function showAlert(msg) { alertBox.textContent = msg; alertBox.hidden = false; }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    alertBox.hidden = true;

    const fields = [...form.querySelectorAll("input")];
    const invalid = fields.filter((f) => !validateField(f));
    if (invalid.length) { invalid[0].focus(); return; }

    const val = (id) => document.getElementById(id).value;
    const body =
      page === "signup"
        ? { full_name: val("fullName").trim(), email: val("email").trim(), mobile: val("mobile").trim(), password: val("password") }
        : { email: val("email").trim(), password: val("password"), role };

    submitBtn.disabled = true;
    try {
      const res = await fetch(`/api/auth/${page}`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      let data = {};
      try { data = await res.json(); } catch (_) {}

      if (res.ok) {
        location.replace("/");
      } else if (res.status === 422) {
        showAlert("Please check your details and try again.");
      } else {
        showAlert(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
      }
    } catch (_) {
      showAlert("Cannot reach the server. Check that the backend is running.");
    } finally {
      submitBtn.disabled = false;
    }
  });
})();
