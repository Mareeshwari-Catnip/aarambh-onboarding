(() => {
  "use strict";

  // ---------- Configuration ----------
  const COMPANY = "Catnip InfoTech Private Limited";
  const NOTICE_VERSION = "1.1"; // change whenever the privacy notice text changes
  const CONSENT_TEXT =
    `I have read the privacy notice and I consent to ${COMPANY} processing my personal data, including my Aadhaar, PAN and bank details, for the purposes listed in it.`;
  const CONSENT_PURPOSES = [
    "Candidate registration and verification of identity, details and documents",
    "Automated AI reading of uploaded documents and comparison with entered details",
    "Creation of the employee record in the HR system (Odoo)",
    "Payroll and statutory compliance (tax, provident fund, salary payment)",
    "Creation of onboarding tasks and notification of HR and IT teams",
  ];
  const MAX_EDU = 6;
  const STATES = [
    "Andhra Pradesh","Arunachal Pradesh","Assam","Bihar","Chhattisgarh","Goa","Gujarat","Haryana",
    "Himachal Pradesh","Jharkhand","Karnataka","Kerala","Madhya Pradesh","Maharashtra","Manipur",
    "Meghalaya","Mizoram","Nagaland","Odisha","Punjab","Rajasthan","Sikkim","Tamil Nadu","Telangana",
    "Tripura","Uttar Pradesh","Uttarakhand","West Bengal","Andaman and Nicobar Islands","Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu","Delhi","Jammu and Kashmir","Ladakh","Lakshadweep","Puducherry",
  ];
  const LEVELS = ["10th (SSLC)", "12th (HSC)", "Diploma", "Bachelor's degree", "Master's degree", "Doctorate", "Other"];

  // ---------- Elements ----------
  const $ = (id) => document.getElementById(id);
  const form = $("regForm");
  const eduList = $("eduList");
  const addBtn = $("addEdu");
  const summary = $("errorSummary");
  const result = $("result");
  const sameAddr = $("sameAddr");
  const permBlock = $("permBlock");

  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const toISO = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const maxDob = new Date(now.getFullYear() - 18, now.getMonth(), now.getDate());
  const minDob = new Date(1950, 0, 1);
  $("dob").max = toISO(maxDob);
  $("dob").min = toISO(minDob);

  document.querySelectorAll(".states").forEach((sel) => {
    sel.innerHTML = '<option value="">Select</option>' + STATES.map((s) => `<option>${s}</option>`).join("");
  });

  // ---------- Job positions (from Odoo via the backend) ----------
  const jobSelect = $("jobPosition");
  const jobDeptNote = $("jobDeptNote");
  const jobDeptById = {};

  const jobsReady = fetch("/api/jobs", { credentials: "same-origin", cache: "no-store" })
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Could not load job positions."))))
    .then((d) => {
      const jobs = Array.isArray(d.jobs) ? d.jobs : [];
      jobSelect.innerHTML = '<option value="">Select</option>' + jobs.map((j) => {
        jobDeptById[j.id] = j.department_name;
        const label = String(j.name).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
        return `<option value="${j.id}">${label}</option>`;
      }).join("");
    })
    .catch(() => {
      jobSelect.innerHTML = '<option value="">Positions unavailable. Reload the page.</option>';
    });

  function showJobDepartment() {
    const dept = jobDeptById[jobSelect.value];
    jobDeptNote.textContent = dept
      ? `Department: ${dept} (reporting manager is assigned automatically).`
      : "Your department and reporting manager are assigned automatically.";
  }
  jobSelect.addEventListener("change", showJobDepartment);

  // ---------- Session: only signed-in candidates can use this page ----------
  let me = null;
  let hasSavedProfile = false;

  function prefill() {
    if (!me) return;
    $("email").value = me.email;
    if (!$("mobile").value) $("mobile").value = me.mobile;
    $("userEmail").textContent = me.email;
    $("userbar").hidden = false;
  }

  // Load the saved profile belonging to the signed-in candidate.
  function setField(id, value) {
    const el = $(id);
    if (el && value !== undefined && value !== null) el.value = String(value);
  }

  function populateSavedProfile(profile) {
    if (!profile || typeof profile !== "object") return;
    const p = profile.personal || {};
    const c = profile.contact || {};
    const current = c.current_address || {};
    const permanent = c.permanent_address || {};
    const emergency = c.emergency_contact || {};
    const identity = profile.identity || {};
    const bank = profile.bank || {};

    setField("firstName", p.first_name);
    setField("middleName", p.middle_name);
    setField("lastName", p.last_name);
    setField("dob", p.date_of_birth);
    setField("gender", p.gender);
    setField("fatherName", p.fathers_name);
    setField("marital", p.marital_status);
    setField("nationality", p.nationality);
    const savedJob = (profile.employment || {}).job_id;
    if (savedJob) jobsReady.then(() => { setField("jobPosition", savedJob); showJobDepartment(); });

    if (c.mobile) setField("mobile", String(c.mobile).replace(/^\+91/, ""));
    setField("address", current.address_line);
    setField("city", current.city);
    setField("state", current.state);
    setField("pin", current.pin_code);

    sameAddr.checked = permanent.same_as_current !== false;
    if (permanent.same_as_current === false) {
      setField("permAddress", permanent.address_line);
      setField("permCity", permanent.city);
      setField("permState", permanent.state);
      setField("permPin", permanent.pin_code);
    }
    applySameAddr();

    setField("emName", emergency.name);
    setField("emRelation", emergency.relationship);
    if (emergency.mobile) setField("emMobile", String(emergency.mobile).replace(/^\+91/, ""));

    setField("aadhaar", identity.aadhaar_number ? formatAadhaar(identity.aadhaar_number) : "");
    setField("aadhaarName", identity.aadhaar_name);
    setField("pan", identity.pan_number);
    setField("panName", identity.pan_name);
    setField("uan", identity.uan);
setField("accHolder", bank.account_holder_name);
setField("bankName", bank.bank_name);
setField("branch", bank.branch);
setField("ifsc", bank.ifsc);
setField("accNo", bank.account_number);
setField("accNoConfirm", bank.account_number);
    const education = Array.isArray(profile.education) ? profile.education : [];
    eduList.innerHTML = "";
    if (education.length) {
      education.slice(0, MAX_EDU).forEach((item) => {
        addEduRow();
        const row = eduList.lastElementChild;
        if (!row) return;
        ["level", "course", "institution", "year_of_passing", "grading", "score"].forEach((key) => {
          const field = row.querySelector(`[name="${key}"]`);
          if (field && item[key] !== undefined && item[key] !== null) field.value = String(item[key]);
        });
      });
    } else {
      addEduRow();
    }
    refreshEduRows();
  }

  async function loadSavedProfile() {
    try {
      const response = await fetch("/api/candidate/profile", {
        credentials: "same-origin",
        cache: "no-store"
      });
      if (response.status === 404) return;
      if (!response.ok) throw new Error("Could not load your saved onboarding details.");
      const data = await response.json();
      if (data.profile) {
        populateSavedProfile(data.profile);
        hasSavedProfile = true;
        const submitButton = form.querySelector('button[type="submit"]');
        if (submitButton) submitButton.textContent = "Update details";
        unlockAllSteps();
      }
    } catch (error) {
      summary.textContent = error.message || "Could not load saved onboarding details.";
      summary.hidden = false;
    }
  }

  fetch("/api/auth/me", { credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : Promise.reject()))
    .then(async (u) => { me = u; prefill(); await loadSavedProfile(); })
    .catch(() => location.replace("/login.html"));

  $("logoutBtn").addEventListener("click", async () => {
    try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch (_) {}
    location.replace("/login.html");
  });

  // ---------- Helpers ----------
  const normMobile = (v) => {
    const s = v.replace(/[\s-]/g, "").replace(/^(\+91|91|0)(?=\d{10}$)/, "");
    return /^[6-9]\d{9}$/.test(s) ? s : "";
  };

  // Verhoeff checksum: the last digit of an Aadhaar number is a check digit
  const VD = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],
             [5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]];
  const VP = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],
             [9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]];
  const verhoeffOk = (num) => {
    let c = 0;
    num.split("").reverse().forEach((ch, i) => { c = VD[c][VP[i % 8][Number(ch)]]; });
    return c === 0;
  };
  const formatAadhaar = (v) => v.replace(/\D/g, "").slice(0, 12).replace(/(\d{4})(?=\d)/g, "$1 ");

  // ---------- Validation rules ----------
  const RULES = {
   name: (v) => (/^\p{L}[\p{L} .'-]{0,49}$/u.test(v) ? "" : "Use letters only (1 to 50 characters)."),
    fullname: (v) => (/^\p{L}[\p{L} .'-]{1,99}$/u.test(v) ? "" : "Use letters only (2 to 100 characters)."),
    text: (v) => (v.length >= 2 && v.length <= 120 ? "" : "Enter 2 to 120 characters."),
    email: (v) => (/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v) ? "" : "Enter a valid email address."),
    mobile: (v) => (normMobile(v) ? "" : "Enter a valid 10-digit mobile number starting with 6 to 9."),
    emMobile: (v) => {
      const n = normMobile(v);
      if (!n) return "Enter a valid 10-digit mobile number starting with 6 to 9.";
      if (n === normMobile($("mobile").value)) return "Use a different number from your own.";
      return "";
    },
    pin: (v) => (/^[1-9]\d{5}$/.test(v) ? "" : "Enter a valid 6-digit PIN code."),
    dob: (v) => {
      const d = new Date(v + "T00:00:00");
      if (isNaN(d)) return "Enter a valid date.";
      if (d > maxDob) return "You must be at least 18 years old.";
      if (d < minDob) return "Enter a valid date of birth.";
      return "";
    },
    aadhaar: (v) => {
      const d = v.replace(/\s/g, "");
      if (!/^[2-9]\d{11}$/.test(d)) return "Enter a valid 12-digit Aadhaar number.";
      if (!verhoeffOk(d)) return "This Aadhaar number is not valid. Please check each digit.";
      return "";
    },
    pan: (v) =>
      /^[A-Z]{3}P[A-Z]\d{4}[A-Z]$/.test(v) ? "" : "Enter a valid PAN, for example ABCPK1234F (the 4th letter is P for individuals).",
    uan: (v) => (/^\d{12}$/.test(v) ? "" : "UAN has exactly 12 digits."),
    ifsc: (v) => (/^[A-Z]{4}0[A-Z0-9]{6}$/.test(v) ? "" : "Enter a valid IFSC, for example ABCD0123456."),
    account: (v) => (/^\d{9,18}$/.test(v) ? "" : "Account number has 9 to 18 digits."),
    accountConfirm: (v) => (v === $("accNo").value.trim() ? "" : "Account numbers do not match."),
    year: (v) => {
      const y = Number(v);
      return Number.isInteger(y) && y >= 1980 && y <= now.getFullYear()
        ? "" : `Enter a year between 1980 and ${now.getFullYear()}.`;
    },
    score: (v, el) => {
      const grading = el.closest(".edu-row").querySelector(".grading").value;
      const max = grading === "CGPA" ? 10 : 100;
      const n = Number(v);
      return isNaN(n) || n < 0 || n > max ? `Enter a value between 0 and ${max}.` : "";
    },
  };
console.log("Last name test:", RULES.name("S"));
  function validateField(el) {
    if (el.disabled) return true; // hidden permanent-address fields are skipped
    let msg = "";
    const isCheck = el.type === "checkbox";
    const empty = isCheck ? !el.checked : el.value.trim() === "";

    if (el.required && empty) {
      msg = isCheck
        ? "You must give consent to continue."
        : el.tagName === "SELECT" ? "Please select an option." : "This field is required.";
    } else if (!empty && !isCheck && RULES[el.dataset.validate]) {
      msg = RULES[el.dataset.validate](el.value.trim(), el);
    }

    el.setAttribute("aria-invalid", msg ? "true" : "false");
    const box = el.closest(".field").querySelector(".error");
    if (box) box.textContent = msg;
    return !msg;
  }

  // ---------- Permanent address toggle ----------
  function applySameAddr() {
    const same = sameAddr.checked;
    permBlock.hidden = same;
    permBlock.querySelectorAll("input, select").forEach((el) => {
      el.disabled = same;
      if (same) {
        el.removeAttribute("aria-invalid");
        el.closest(".field").querySelector(".error").textContent = "";
      }
    });
  }
  sameAddr.addEventListener("change", applySameAddr);

  // ---------- Education rows ----------
  let rowCounter = 0;

  function addEduRow() {
    if (eduList.children.length >= MAX_EDU) return;
    const id = ++rowCounter;
    const row = document.createElement("div");
    row.className = "edu-row";
    row.innerHTML = `
      <div class="edu-head"><span class="edu-title"></span>
        <button type="button" class="link-btn remove">Remove</button></div>
      <div class="grid">
        <div class="field">
          <label for="lvl${id}">Level <b class="req">*</b></label>
          <select id="lvl${id}" name="level" required>
            <option value="">Select</option>${LEVELS.map((l) => `<option>${l}</option>`).join("")}
          </select><small class="error"></small>
        </div>
        <div class="field">
          <label for="crs${id}">Course / Degree <b class="req">*</b></label>
          <input id="crs${id}" name="course" data-validate="text" required>
          <small class="error"></small>
        </div>
        <div class="field">
          <label for="ins${id}">Institution / University <b class="req">*</b></label>
          <input id="ins${id}" name="institution" data-validate="text" required>
          <small class="error"></small>
        </div>
        <div class="field">
          <label for="yr${id}">Year of passing <b class="req">*</b></label>
          <input id="yr${id}" name="year_of_passing" inputmode="numeric" maxlength="4" data-validate="year" required>
          <small class="error"></small>
        </div>
        <div class="field">
          <label for="gr${id}">Grading <b class="req">*</b></label>
          <select id="gr${id}" name="grading" class="grading" required>
            <option value="Percentage">Percentage</option>
            <option value="CGPA">CGPA (out of 10)</option>
          </select><small class="error"></small>
        </div>
        <div class="field">
          <label for="sc${id}">Marks / CGPA <b class="req">*</b></label>
          <input id="sc${id}" name="score" inputmode="decimal" data-validate="score" required>
          <small class="error"></small>
        </div>
      </div>`;
    eduList.appendChild(row);
    refreshEduRows();
  }

  function refreshEduRows() {
    [...eduList.children].forEach((row, i) => {
      row.querySelector(".edu-title").textContent = `Qualification ${i + 1}`;
      row.querySelector(".remove").hidden = eduList.children.length === 1;
    });
    addBtn.hidden = eduList.children.length >= MAX_EDU;
  }

  addBtn.addEventListener("click", addEduRow);
  eduList.addEventListener("click", (e) => {
    if (e.target.classList.contains("remove")) {
      e.target.closest(".edu-row").remove();
      refreshEduRows();
    }
  });
  eduList.addEventListener("change", (e) => {
    if (e.target.classList.contains("grading")) {
      const score = e.target.closest(".edu-row").querySelector('[name="score"]');
      if (score.value) validateField(score);
    }
  });

  // ---------- Live input handling and validation ----------
  form.addEventListener("input", (e) => {
    const el = e.target;
    // Keep special fields in the right shape while typing
    if (el.id === "aadhaar") el.value = formatAadhaar(el.value);
    if (el.id === "pan" || el.id === "ifsc") el.value = el.value.toUpperCase().replace(/[^A-Z0-9]/g, "");
    if (["uan", "accNo", "accNoConfirm", "pin", "permPin"].includes(el.id)) el.value = el.value.replace(/\D/g, "");

    if (el.getAttribute("aria-invalid") === "true") validateField(el);
    if (el.id === "mobile" && $("emMobile").value) validateField($("emMobile"));
    if (el.id === "accNo" && $("accNoConfirm").value) validateField($("accNoConfirm"));
  });
  form.addEventListener("focusout", (e) => {
    if (e.target.matches("input, select")) validateField(e.target);
  });
  form.addEventListener("change", (e) => {
    if (e.target.matches("select, input[type=checkbox], input[type=date]")) validateField(e.target);
  });

  // ---------- Submit ----------
  const mask = (s, keep) => (s.length <= keep ? s : "*".repeat(s.length - keep) + s.slice(-keep));

  function renderCandidateSummary(data) {
    const host = $("candidateSummary");
    if (!host) return;
    host.replaceChildren();

    const addSection = (heading, entries) => {
      const section = document.createElement("section");
      section.className = "summary-section";
      const h = document.createElement("h3");
      h.textContent = heading;
      section.appendChild(h);
      const dl = document.createElement("dl");
      dl.className = "summary-grid";
      entries.forEach(([label, value]) => {
        if (value === undefined || value === null || String(value).trim() === "") return;
        const wrap = document.createElement("div");
        const dt = document.createElement("dt");
        const dd = document.createElement("dd");
        dt.textContent = label;
        dd.textContent = String(value);
        wrap.append(dt, dd);
        dl.appendChild(wrap);
      });
      section.appendChild(dl);
      host.appendChild(section);
    };

    const p = data.personal || {};
    const c = data.contact || {};
    const a = c.current_address || {};
    const e = c.emergency_contact || {};
    const id = data.identity || {};
    const b = data.bank || {};
    addSection("Personal details", [
      ["Full name", [p.first_name, p.middle_name, p.last_name].filter(Boolean).join(" ")],
      ["Date of birth", p.date_of_birth], ["Gender", p.gender],
      ["Father's name", p.fathers_name], ["Marital status", p.marital_status],
      ["Nationality", p.nationality]
    ]);
    addSection("Contact information", [
      ["Email", c.personal_email], ["Mobile", c.mobile],
      ["Current address", [a.address_line, a.city, a.state, a.pin_code].filter(Boolean).join(", ")],
      ["Emergency contact", e.name], ["Relationship", e.relationship],
      ["Emergency mobile", e.mobile]
    ]);
    addSection("Identity details", [
      ["Aadhaar", id.aadhaar_number], ["Name on Aadhaar", id.aadhaar_name],
      ["PAN", id.pan_number], ["Name on PAN", id.pan_name], ["UAN", id.uan]
    ]);
 addSection("Bank details", [
    ["Account holder", b.account_holder_name],
    ["Bank", b.bank_name],
    ["Branch", b.branch],
    ["Account number", b.account_number],
    ["IFSC", b.ifsc]
]);

    const education = Array.isArray(data.education) ? data.education : [];
    if (education.length) {
      const section = document.createElement("section");
      section.className = "summary-section";
      const h = document.createElement("h3");
      h.textContent = "Educational qualifications";
      section.appendChild(h);
      education.forEach((item, index) => {
        const line = document.createElement("p");
        line.textContent = `Qualification ${index + 1}: ${[
          item.level, item.course, item.institution, item.year_of_passing, item.grading, item.score
        ].filter((v) => v !== undefined && v !== null && String(v) !== "").join(" · ")}`;
        section.appendChild(line);
      });
      host.appendChild(section);
    }
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!wizIsLast()) { goNext(); return; }
    const fields = [...form.querySelectorAll("input, select")];
    const invalid = fields.filter((f) => !validateField(f));

    if (invalid.length) {
      summary.textContent = `Please correct ${invalid.length} highlighted field${invalid.length > 1 ? "s" : ""} before submitting.`;
      summary.hidden = false;
      showStepFor(invalid[0]);
      invalid[0].focus();
      invalid[0].scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    summary.hidden = true;

    const v = (id) => $(id).value.trim();
    const same = sameAddr.checked;
    const payload = {
      personal: {
        first_name: v("firstName"),
        middle_name: v("middleName"),
        last_name: v("lastName"),
        date_of_birth: v("dob"),
        gender: v("gender"),
        fathers_name: v("fatherName"),
        marital_status: v("marital"),
        nationality: v("nationality"),
      },
      employment: { job_id: Number(v("jobPosition")) },
      contact: {
        personal_email: v("email").toLowerCase(),
        mobile: "+91" + normMobile(v("mobile")),
        current_address: { address_line: v("address"), city: v("city"), state: v("state"), pin_code: v("pin") },
        permanent_address: {
          same_as_current: same,
          address_line: same ? v("address") : v("permAddress"),
          city: same ? v("city") : v("permCity"),
          state: same ? v("state") : v("permState"),
          pin_code: same ? v("pin") : v("permPin"),
        },
        emergency_contact: {
          name: v("emName"),
          relationship: v("emRelation"),
          mobile: "+91" + normMobile(v("emMobile")),
        },
      },
     identity: {
    aadhaar_number: v("aadhaar"),
    aadhaar_name: v("aadhaarName"),
    pan_number: v("pan"),
    pan_name: v("panName"),
    uan: v("uan")
},
   bank: {
    account_holder_name: document.getElementById("accHolder").value.trim(),
    bank_name: document.getElementById("bankName").value.trim(),
    branch: document.getElementById("branch").value.trim(),
    ifsc: document.getElementById("ifsc").value.trim(),
    account_number: document.getElementById("accNo").value.trim()
},
      education: [...eduList.children].map((row) => {
        const get = (n) => row.querySelector(`[name="${n}"]`).value.trim();
        return {
          level: get("level"),
          course: get("course"),
          institution: get("institution"),
          year_of_passing: Number(get("year_of_passing")),
          grading: get("grading"),
          score: Number(get("score")),
        };
      }),
      dpdp_consent: {
        consent_given: Boolean(form.querySelector('input[type="checkbox"][required]')?.checked),
        notice_version: NOTICE_VERSION,
        purposes: CONSENT_PURPOSES,
        consent_text: CONSENT_TEXT,
        given_at_client: new Date().toISOString(), // the backend will add its own server timestamp
      },
    };

    // Submit the candidate profile to FastAPI
    summary.textContent = hasSavedProfile ? "Updating your onboarding details..." : "Submitting your registration...";
    summary.hidden = false;
    const submitButton = form.querySelector('button[type="submit"]');
    if (submitButton) submitButton.disabled = true;

    try {
      const response = await fetch("/api/candidate/profile", {
        method: "POST",
        headers: {
          "Content-Type": "application/json"
        },
        credentials: "same-origin",
        body: JSON.stringify(payload)
      });

      let apiResult = {};
      try {
        apiResult = await response.json();
      } catch (_) {
        throw new Error("Unable to read the server response. Please try again.");
      }

      if (!response.ok) {
        throw new Error(apiResult.detail || "Registration submission failed.");
      }

      // Show only masked sensitive values in the on-screen preview.
      const preview = JSON.parse(JSON.stringify(payload));
      preview.identity.aadhaar_number =
        "XXXX XXXX " + payload.identity.aadhaar_number.slice(-4);
      preview.identity.pan_number = mask(payload.identity.pan_number, 4);

      if (preview.identity.uan) {
        preview.identity.uan = mask(preview.identity.uan, 4);
      }

      preview.bank.account_number = mask(payload.bank.account_number, 4);

      hasSavedProfile = true;
      if (submitButton) {
        submitButton.disabled = false;
        submitButton.textContent = "Update details";
      }
      renderCandidateSummary(preview);
      $("payload").textContent = JSON.stringify(preview, null, 2);
      $("jsonToggle").hidden = false;
      $("payload").hidden = true;
      summary.hidden = true;
      form.hidden = true;
      result.hidden = false;
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (error) {
      if (submitButton) submitButton.disabled = false;
      summary.textContent =
        error.message || "Unable to submit registration. Please try again.";
      summary.hidden = false;
    }
  });

  // ---------- Optional JSON view for debugging ----------
  $("jsonToggle").addEventListener("click", () => {
    const pre = $("payload");
    const show = pre.hidden;
    pre.hidden = !show;
    $("jsonToggle").textContent = show ? "Hide JSON" : "View JSON";
  });

  // ---------- Back and reset controls ----------
  $("backBtn").addEventListener("click", () => {
    result.hidden = true;
    form.hidden = false;
    showStep(0, false);
    $("payload").hidden = true;
    $("jsonToggle").textContent = "View JSON";
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  form.addEventListener("reset", () => {
    setTimeout(() => {
      eduList.innerHTML = "";
      addEduRow();
      applySameAddr();
      prefill();
      if (hasSavedProfile) loadSavedProfile();
      summary.hidden = true;
      form.querySelectorAll(".error").forEach((el) => {
        el.textContent = "";
      });
      form.querySelectorAll("[aria-invalid]").forEach((el) => {
        el.removeAttribute("aria-invalid");
      });
    }, 0);
  });

  // ---------- Step-by-step wizard ----------
  const sections = [...form.querySelectorAll(":scope > section.card")];
  const stepsHost = document.createElement("div");
  stepsHost.className = "wiz-steps";
  stepsHost.setAttribute("role", "tablist");
  form.prepend(stepsHost);
  const titles = sections.map((s) => [...s.querySelector("h2").childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim()
    .replace(/\s*\(.*\)$/, "").replace("Identity Details", "Identity").replace("Educational Qualifications", "Education").replace("Privacy Notice and Consent", "Consent"));
  stepsHost.innerHTML = titles.map((t, i) => `<button type="button" data-i="${i}"><i>${i + 1}</i>${t}</button>`).join("");

  const actionsBar = form.querySelector(".actions");
  const submitBtn = actionsBar.querySelector('button[type="submit"]');
  const resetBtn = actionsBar.querySelector('button[type="reset"]');
  if (resetBtn) resetBtn.hidden = true;
  const nav = document.createElement("div");
  nav.className = "wiz-nav";
  nav.innerHTML = '<button type="button" class="btn ghost" id="wizBack">← Back</button><button type="button" class="btn" id="wizNext">Save and continue →</button>';
  actionsBar.before(nav);
  nav.appendChild(actionsBar);
  actionsBar.style.margin = "0";
  const wizBack = $("wizBack"), wizNext = $("wizNext");

  let step = 0, reached = 0;
  const wizIsLast = () => step === sections.length - 1;

  function showStep(i, scroll = true) {
    step = Math.max(0, Math.min(sections.length - 1, i));
    reached = Math.max(reached, step);
    sections.forEach((s, k) => { s.hidden = k !== step; });
    [...stepsHost.children].forEach((b, k) => {
      b.classList.toggle("active", k === step);
      b.classList.toggle("done", k < reached && k !== step);
      b.setAttribute("aria-selected", String(k === step));
    });
    wizBack.style.visibility = step === 0 ? "hidden" : "visible";
    wizNext.hidden = wizIsLast();
    actionsBar.hidden = !wizIsLast();
    $("stepNo") && ($("stepNo").textContent = `Section ${step + 1} of ${sections.length}`);
    if (scroll) window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function validateSection(i) {
    const bad = [...sections[i].querySelectorAll("input, select")].filter((f) => !validateField(f));
    if (bad.length) {
      summary.textContent = `Please correct ${bad.length} highlighted field${bad.length > 1 ? "s" : ""} to continue.`;
      summary.hidden = false;
      bad[0].focus();
      bad[0].scrollIntoView({ behavior: "smooth", block: "center" });
      return false;
    }
    summary.hidden = true;
    return true;
  }

  function goNext() { if (validateSection(step)) showStep(step + 1); }
  function showStepFor(el) {
    const i = sections.findIndex((s) => s.contains(el));
    if (i >= 0) showStep(i, false);
  }
  wizNext.addEventListener("click", goNext);
  wizBack.addEventListener("click", () => { summary.hidden = true; showStep(step - 1); });
  stepsHost.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-i]");
    if (!b) return;
    const i = Number(b.dataset.i);
    if (i <= step) { summary.hidden = true; return showStep(i); }
    // moving forward: every section on the way must be valid
    for (let k = step; k < i; k++) { showStep(k, false); if (!validateSection(k)) return; }
    showStep(i);
  });
  function unlockAllSteps() { reached = sections.length - 1; showStep(step, false); }

  // ---------- Initial setup ----------
  applySameAddr();
  addEduRow();
  showStep(0, false);
})();
