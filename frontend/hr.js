
(() => {
    "use strict";
  let ODOO_URL = "http://localhost:8069"; // replaced by the real Odoo address from the backend

  const $ = (id) => document.getElementById(id);

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[c]));

  const LABEL = {
    registration_pending: "Registration pending",
    document_pending: "Documents pending",
    hr_review_pending: "HR review pending",
    approved: "Approved",
    employee_created: "Employee created",
    onboarding_in_progress: "Onboarding in progress",
    completed: "Completed",
  };

  const COLOR = {
    registration_pending: "#9fb2b8",
    document_pending: "#f5b83d",
    hr_review_pending: "#7766e8",
    approved: "#5fd64c",
    employee_created: "#3b82c4",
    onboarding_in_progress: "#ff7a59",
    completed: "#2e9e5b"
  };

  const DONE = {
    registration_pending: 1,
    document_pending: 2,
    hr_review_pending: 3,
    approved: 4,
    employee_created: 5,
    onboarding_in_progress: 5,
    completed: 7
  };

  const EVENT = {
    registration_pending: "created an account",
    document_pending: "submitted registration details",
    hr_review_pending: "submitted documents for HR review",
    approved: "was approved by HR",
    employee_created: "now has an employee profile in Odoo",
    onboarding_in_progress: "has onboarding tasks assigned",
    completed: "completed onboarding"
  };

  const GRADS = [
    "linear-gradient(135deg,#ff7a59,#ff9d6c)",
    "linear-gradient(135deg,#5fd64c,#3fa832)",
    "linear-gradient(135deg,#7766e8,#9b8cf5)",
    "linear-gradient(135deg,#f5b83d,#f08a3c)",
    "linear-gradient(135deg,#3b82c4,#5aa6e0)"
  ];

  const SAMPLE = [
    ["Ananya Sharma", "Software Engineer", "completed", 21],
    ["Rohan Mehta", "QA Analyst", "onboarding_in_progress", 9],
    ["Priya Nair", "HR Executive", "employee_created", 7],
    ["Arjun Reddy", "Business Analyst", "approved", 5],
    ["Sneha Iyer", "UI/UX Designer", "hr_review_pending", 3],
    ["Karthik Subramanian", "Backend Developer", "hr_review_pending", 2],
    ["Meera Joshi", "Data Analyst", "document_pending", 2],
    ["Vikram Singh", "DevOps Engineer", "document_pending", 1],
    ["Divya Menon", "Support Engineer", "registration_pending", 1],
    ["Rahul Verma", "Software Engineer", "registration_pending", 0],
  ].map(([name, position, status, daysAgo], i) => ({
    id: "s" + i,
    name,
    position,
    status,
    sample: true,
    email: name.toLowerCase().replace(/[^a-z]+/g, ".") + "@example.com",
    created: new Date(
      Date.now() - daysAgo * 864e5 - (i * 37 + 12) * 6e4
    )
  }));

  let statuses = Object.keys(LABEL);
  let real = [];

  const selectedCandidateIds = new Set();
  let bulkValidationRunning = false;

  const initials = (n) =>
    String(n || "?")
      .split(/\s+/)
      .map((w) => w[0])
      .slice(0, 2)
      .join("")
      .toUpperCase();

  const grad = (s) =>
    GRADS[[...String(s)].reduce((a, c) => a + c.charCodeAt(0), 0) % GRADS.length];

  const fmtDate = (d) =>
    d instanceof Date && !Number.isNaN(d.getTime())
      ? d.toLocaleDateString("en-GB", {
          day: "2-digit",
          month: "short",
          year: "numeric"
        })
      : "—";

  function ago(d) {
    if (!(d instanceof Date) || Number.isNaN(d.getTime())) return "";

    const m = Math.round((Date.now() - d.getTime()) / 6e4);

    if (m < 1) return "just now";
    if (m < 60) return `${m} min ago`;
    if (m < 1440) return `${Math.round(m / 60)} h ago`;

    const days = Math.round(m / 1440);

    return days < 8
      ? `${days} day${days > 1 ? "s" : ""} ago`
      : fmtDate(d);
  }

  function allRows() {
    return [
      ...real,
      ...($("sampleToggle").checked ? SAMPLE : [])
    ].sort((a, b) => b.created - a.created);
  }

  // Dashboard statistics and pipeline
  function renderKpisAndPipeline(rows) {
    const count = (list) =>
      rows.filter((r) => list.includes(r.status)).length;

    $("kTotal").textContent = rows.length;

    $("kAwaiting").textContent = count([
      "registration_pending",
      "document_pending",
      "hr_review_pending"
    ]);

    $("kOnboarding").textContent = count([
      "approved",
      "employee_created",
      "onboarding_in_progress"
    ]);

    $("kDone").textContent = count(["completed"]);

    const counts = statuses.map((s) =>
      rows.filter((r) => r.status === s).length
    );

    const max = Math.max(1, ...counts);

    $("pipeRows").innerHTML = statuses.map((s, i) => `
      <div class="pipe-row">
        <span>${esc(LABEL[s] || s)}</span>
        <div class="pipe-track">
          <div
            class="pipe-fill"
            style="width:${(counts[i] / max) * 100}%;background:${COLOR[s] || "#9fb2b8"}"
          ></div>
        </div>
        <em>${counts[i]}</em>
      </div>
    `).join("");
  }

  // Recent activity
  function renderFeed(rows) {
    const top = rows.slice(0, 6);

    $("feed").innerHTML = top.length
      ? top.map((r) => `
          <li>
            <span class="avatar" style="background:${grad(r.name)}">
              ${esc(initials(r.name))}
            </span>
            <div>
              <b>${esc(r.name)}</b>
              ${EVENT[r.status] || "updated"}
              <time>${ago(r.created)}</time>
            </div>
          </li>
        `).join("")
      : '<li class="empty">No activity yet.</li>';
  }

  // Candidate table with individual selection
  function renderTable(rows) {
    const q = $("q").value.trim().toLowerCase();
    const f = $("statusFilter").value;

    const list = rows.filter((r) =>
      (!f || r.status === f) &&
      (
        !q ||
        r.name.toLowerCase().includes(q) ||
        r.email.toLowerCase().includes(q)
      )
    );

    // Once the Odoo employee exists, document validation is finished for that candidate.
    const isDone = (r) => ["employee_created", "onboarding_in_progress", "completed"].includes(r.status);

    const realVisible = list.filter((r) => !r.sample && !isDone(r));

    $("rows").innerHTML = list.length
      ? list.map((r) => `
          <tr>
            <td>
              ${(r.sample || isDone(r)) ? "" : `
                <input
                  type="checkbox"
                  class="candidate-select"
                  data-id="${esc(r.id)}"
                  aria-label="Select ${esc(r.name)}"
                  ${selectedCandidateIds.has(String(r.id)) ? "checked" : ""}
                >
              `}
            </td>

            <td>
              <div class="cand">
                <span class="avatar" style="background:${grad(r.name)}">
                  ${esc(initials(r.name))}
                </span>

                <div>
                  <b>
                    ${esc(r.name)}
                    ${r.sample ? '<span class="tag-sample">Sample</span>' : ""}
                  </b>
                  <span>${esc(r.email)}</span>
                </div>
              </div>
            </td>

            <td>${esc(r.position || "Not assigned yet")}</td>

            <td>
              <span class="chip s-${esc(r.status)}">
                ${esc(LABEL[r.status] || r.status)}
              </span>
            </td>

            <td>
              <div
                class="mini-bar"
                title="${Math.round(((DONE[r.status] || 1) / 7) * 100)}%"
              >
                <i style="width:${((DONE[r.status] || 1) / 7) * 100}%"></i>
              </div>
            </td>

            <td>${fmtDate(r.created)}</td>

            <td>
              ${
                r.sample
                  ? '<span class="report-note">Preview only</span>'
                  : isDone(r)
                  ? `<a class="btn ghost sm" target="_blank" rel="noopener"
                       href="${ODOO_URL}/odoo/employees${r.odooId ? "/" + encodeURIComponent(r.odooId) : ""}">
                       View in Odoo ↗</a>
                     <button type="button" class="btn ghost sm onboarding-btn" data-id="${r.id}">Onboarding tasks</button>`
                  : `
                    <button
                      class="action-btn validate-btn"
                      type="button"
                      data-id="${esc(r.id)}"
                    >
                      Validate documents
                    </button>
                  `
              }
            </td>
          </tr>
        `).join("")
      : '<tr><td colspan="7" class="empty">No candidates match your search.</td></tr>';

    // Update Select All checkbox
    const selectAll = $("selectAllCandidates");

    const selectedVisible = realVisible.filter((r) =>
      selectedCandidateIds.has(String(r.id))
    ).length;

    if (selectAll) {
      selectAll.checked =
        realVisible.length > 0 &&
        selectedVisible === realVisible.length;

      selectAll.indeterminate =
        selectedVisible > 0 &&
        selectedVisible < realVisible.length;

      selectAll.disabled =
        realVisible.length === 0 || bulkValidationRunning;
    }

    updateBulkSelectionUI();
  }

  function render() {
    const rows = allRows();

    $("sampleBanner").hidden = !$("sampleToggle").checked;

    renderKpisAndPipeline(rows);
    renderFeed(rows);
    renderTable(rows);
  }

  // Update selected count and bulk validation button
  function updateBulkSelectionUI() {
    const countEl = $("selectedCount");
    const validateBtn = $("validateSelectedBtn");

    if (countEl) {
      countEl.textContent =
        `${selectedCandidateIds.size} candidate${selectedCandidateIds.size === 1 ? "" : "s"} selected`;
    }

    if (validateBtn) {
      validateBtn.disabled =
        selectedCandidateIds.size === 0 || bulkValidationRunning;

      validateBtn.textContent = bulkValidationRunning
        ? "Validating selected…"
        : "Validate Selected";
    }
  }

  // API helper
  async function apiJson(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers: {
        ...(options.headers || {})
      }
    });

    let data = {};

    try {
      data = await response.json();
    } catch (_) {}

    if (!response.ok) {
      throw new Error(data.detail || `Request failed (${response.status})`);
    }

    return data;
  }

  const pretty = (value) =>
    value === null || value === undefined || value === ""
      ? "—"
      : typeof value === "object"
        ? JSON.stringify(value)
        : String(value);

  // Mask sensitive information before displaying report notes
  function maskSensitiveText(value) {
    return String(value ?? "")
      .replace(/\b(?:\d{4}[\s-]?){2}\d{4}\b/g, (match) => {
        const digits = match.replace(/\D/g, "");
        return "XXXX XXXX " + digits.slice(-4);
      })
      .replace(/\b[A-Z]{5}\d{4}[A-Z]\b/gi, (match) =>
        match.slice(0, 2) + "****" + match.slice(-2)
      )
      .replace(/\b\d{9,18}\b/g, (match) =>
        "X".repeat(match.length - 4) + match.slice(-4)
      );
  }

  function statusClass(status) {
    const s = String(status || "unknown").toLowerCase();

    if (s.includes("match") && !s.includes("mismatch")) return "matched";
    if (s.includes("mismatch") || s.includes("fail")) return "mismatched";
    if (s.includes("missing")) return "missing";
    if (s.includes("pending")) return "pending";

    return "unknown";
  }

  function badge(status) {
    const cls = statusClass(status);

    return `<span class="v-badge v-${cls}">${esc(status || "Unknown")}</span>`;
  }

  function firstArray(obj, keys) {
    for (const key of keys) {
      if (Array.isArray(obj?.[key])) return obj[key];
    }

    return [];
  }

  // Render field-level comparison table
  function renderFieldTable(fields) {
    if (!fields.length) {
      return '<p class="report-empty">No field-level comparison details were returned for this document.</p>';
    }

    return `
      <div class="table-wrap">
        <table class="validation-table">
          <thead>
            <tr>
              <th>Field</th>
              <th>Candidate-entered value</th>
              <th>Document-extracted value</th>
              <th>Result</th>
              <th>Confidence</th>
            </tr>
          </thead>

          <tbody>
            ${fields.map((f) => {
              const field =
                f.field || f.field_name || f.label || f.name || "Field";

              const candidate =
                f.candidate_value ??
                f.entered_value ??
                f.profile_value ??
                f.expected_value;

              const extracted =
                f.document_value ??
                f.extracted_value ??
                f.actual_value ??
                f.value;

              const result =
                f.status ||
                f.result ||
                (
                  f.matched === true
                    ? "matched"
                    : f.matched === false
                      ? "mismatched"
                      : "unknown"
                );

              const confidence =
                f.confidence === undefined || f.confidence === null
                  ? "—"
                  : `${Math.round(
                      Number(f.confidence) *
                      (Number(f.confidence) <= 1 ? 100 : 1)
                    )}%`;

              return `
                <tr>
                  <td>${esc(field)}</td>
                  <td>${esc(pretty(candidate))}</td>
                  <td>${esc(pretty(extracted))}</td>
                  <td>${badge(result)}</td>
                  <td>${esc(confidence)}</td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

    function renderCandidateMail(m, candidateId) {
    if (!m || typeof m !== "object" || m.status === "disabled") return "";
    const text = {
      sent: `A mail listing ${m.issues} item(s) to correct was sent to ${m.to || "the candidate"}.`,
      already_sent: "The candidate was already mailed about these same items.",
      no_issues: "Everything matches, so no mail was needed.",
      skipped: "Mismatches were found, but no mail was sent because email is not set up.",
      failed: "Mismatches were found, but the mail could not be sent. Check the backend terminal."
    }[m.status] || "";
    if (!text) return "";
    const link = m.report_file
      ? ` <a href="/api/hr/candidates/${encodeURIComponent(candidateId)}/validation-report" target="_blank" rel="noopener">View discrepancy report</a>`
      : "";
    return `<article class="validation-doc"><div class="validation-head"><h3>Mail to candidate</h3></div><p>${esc(text)}${link}</p></article>`;
  }
  // CrewAI review (advisory) shown above the document tables
  function renderAiReview(ai) {
    if (!ai || typeof ai !== "object") return "";
    const note = esc(ai.note || "AI review is advisory. HR must inspect the original documents.");
    const label = { looks_consistent: "Looks consistent", inspect_flagged_items: "Inspect flagged items", request_reupload: "Request re-upload" };
    const action = { accept: "Accept", inspect_original: "Inspect original", request_reupload: "Request re-upload" };

    if (ai.status === "completed") {
      const rows = (ai.items || []).map((i) => `
        <tr><td>${esc(i.document_type)}</td><td>${esc(i.field)}</td><td>${esc(i.severity)}</td>
            <td>${esc(i.explanation)}</td><td>${esc(action[i.recommended_action] || i.recommended_action)}</td></tr>`).join("");
      return `
        <article class="validation-doc">
          <div class="validation-head"><h3>AI review (CrewAI)</h3>
            <span class="badge">${esc(label[ai.overall_recommendation] || ai.overall_recommendation)}</span></div>
          <p>${esc(ai.summary)}</p>
          ${rows ? `<div style="overflow-x:auto"><table class="validation-table"><thead><tr>
            <th>Document</th><th>Field</th><th>Severity</th><th>Why</th><th>Suggested action</th></tr></thead>
            <tbody>${rows}</tbody></table></div>` : ""}
          <p class="report-note">${note}</p>
        </article>`;
    }
    const text = {
      not_needed: ai.summary || "No AI review was needed.",
      unavailable: ai.detail || "AI review is not available.",
      failed: ai.detail || "The AI review could not be completed.",
      disabled: "AI review is switched off.",
    }[ai.status];
    return text ? `<p class="report-note"><b>AI review:</b> ${esc(text)}</p>` : "";
  }

  // Render individual candidate validation report
  function renderReport(report, candidate) {
    $("validationPanel").hidden = false;
    if (window.AarambhApproval) window.AarambhApproval.open(candidate);

    $("reportTitle").textContent =
      `Document validation – ${candidate.name}`;

    $("reportSubtitle").textContent =
      `Candidate ID: ${candidate.id} · AI-assisted comparison report`;

    const counts = report.counts || report.summary || {};

    const matched =
      counts.matched ?? report.matched_count ?? 0;

    const mismatched =
      counts.mismatched ?? report.mismatched_count ?? 0;

    const missing =
      counts.missing ?? report.missing_count ?? 0;

    const total =
      counts.total ??
      report.total_fields ??
      (Number(matched) + Number(mismatched) + Number(missing));

    const docs = firstArray(report, [
      "documents",
      "document_results",
      "results",
      "document_reports"
    ]);

    let html = `
      <div class="validation-summary">
        <div class="validation-stat">
          <b>${esc(matched)}</b>
          <span>Matched fields</span>
        </div>

        <div class="validation-stat">
          <b>${esc(mismatched)}</b>
          <span>Mismatched fields</span>
        </div>

        <div class="validation-stat">
          <b>${esc(missing)}</b>
          <span>Missing fields</span>
        </div>

        <div class="validation-stat">
          <b>${esc(total)}</b>
          <span>Total fields checked</span>
        </div>
      </div>
    `;

    html += `
      <p>
        <b>Overall result:</b>
        ${badge(report.overall_status || report.status || "Review required")}
      </p>
    `;

    if (report.message) {
      html += `<p class="report-note">${esc(report.message)}</p>`;
    }

    if (docs.length) {
      html += docs.map((doc, index) => {
        const docName =
          doc.document_type ||
          doc.doc_type ||
          doc.type ||
          doc.name ||
          `Document ${index + 1}`;

        const docStatus =
          doc.status || doc.overall_status || "Processed";

        const matchedRows = (doc.matched || []).map((item) => ({
          ...item,
          status: "Matched"
        }));

        const mismatchedRows = (doc.mismatched || []).map((item) => ({
          ...item,
          status: item.reason ? "Review required" : "Mismatched"
        }));

        const missingRows = (doc.missing || []).map((item) => ({
          ...item,
          status:
            item.missing_from === "document"
              ? "Missing from document"
              : item.missing_from === "candidate_profile"
                ? "Missing from candidate profile"
                : "Missing"
        }));

        const comparisonRows = [
          ...matchedRows,
          ...mismatchedRows,
          ...missingRows
        ];

        const alternativeRows = firstArray(doc, [
          "comparisons",
          "fields",
          "field_results",
          "checks"
        ]);

        const fieldRows = comparisonRows.length
          ? renderFieldTable(comparisonRows)
          : alternativeRows.length
            ? renderFieldTable(alternativeRows)
            : '<p class="report-empty">No field-level comparison details are available for this document.</p>';

        const notes = Array.isArray(doc.notes) ? doc.notes : [];

        const notesHtml = notes.length
          ? `
            <p class="report-note">
              ${esc(notes.map(maskSensitiveText).join("; "))}
            </p>
          `
          : "";

        return `
          <article class="validation-doc">
            <div class="validation-head">
              <h3>${esc(docName)}</h3>
              ${badge(docStatus)}
            </div>

            ${fieldRows}
            ${notesHtml}
          </article>
        `;
      }).join("");

    } else {
      const flat = firstArray(report, [
        "comparisons",
        "field_results",
        "fields"
      ]);

      if (flat.length) {
        html += `
          <article class="validation-doc">
            <h3>Field comparison</h3>
            ${renderFieldTable(flat)}
          </article>
        `;
      } else {
        html += `
          <p class="report-empty">
            The validation endpoint returned a report, but no document-level
            field list was found. Check the report JSON structure in the backend.
          </p>
        `;
      }
    }

    const missingDocs = firstArray(report, [
      "missing_documents",
      "required_documents_missing"
    ]);

    if (missingDocs.length) {
      html += `
        <article class="validation-doc">
          <h3>Missing mandatory documents</h3>
          <p>
            ${missingDocs.map((x) =>
              esc(
                typeof x === "object"
                  ? x.doc_type || x.name || JSON.stringify(x)
                  : x
              )
            ).join(", ")}
          </p>
        </article>
      `;
    }

    html = renderCandidateMail(report.candidate_mail, report.candidate_id) + renderAiReview(report.ai_review) + html;
    $("reportContent").innerHTML = html;

    $("validationPanel").scrollIntoView({
      behavior: "smooth",
      block: "start"
    });
  }

  // Individual candidate validation
  async function validateCandidate(candidateId, button) {
    const candidate = real.find(
      (r) => String(r.id) === String(candidateId)
    );

    if (!candidate) return;

    const oldText = button.textContent;

    button.disabled = true;
    button.textContent = "Validating…";

    $("validationPanel").hidden = false;

    $("reportTitle").textContent =
      `Document validation – ${candidate.name}`;

    $("reportSubtitle").textContent =
      "Extracting uploaded documents and comparing details. This may take a little while.";

    $("reportContent").innerHTML = `
      <p class="report-empty">
        AWS Bedrock document extraction is running. Please keep this page open.
      </p>
    `;

    $("validationPanel").scrollIntoView({
      behavior: "smooth",
      block: "start"
    });

    try {
      const report = await apiJson(
        `/api/hr/candidates/${encodeURIComponent(candidateId)}/validate-documents`,
        { method: "POST" }
      );

      renderReport(report, candidate);

    } catch (err) {
      $("reportContent").innerHTML = `
        <p class="report-error">
          ${esc(err.message)}.
          Check that the candidate has uploaded the required documents
          and that the Bedrock configuration is available.
        </p>
      `;

    } finally {
      button.disabled = false;
      button.textContent = oldText;
    }
  }

  // Render results of bulk validation
  function renderBulkResults(data) {
    const results = Array.isArray(data.results)
      ? data.results
      : [];

    const rowsHtml = results.map((item) => {
      const candidate = real.find(
        (r) => String(r.id) === String(item.candidate_id)
      );

      const name =
        item.candidate_name ||
        candidate?.name ||
        `Candidate ${item.candidate_id}`;

      const resultText = item.success
        ? (
            item.report?.overall_status ||
            item.report?.status ||
            "Validation completed"
          )
        : (
            item.error ||
            "Validation failed"
          );

      return `
        <tr>
          <td>${esc(name)}</td>
          <td>${esc(item.candidate_id)}</td>

          <td>
            ${
              item.success
                ? badge(resultText)
                : `<span class="v-badge v-mismatched">${esc(resultText)}</span>`
            }
          </td>

          <td>
            ${
              item.success
                ? `
                  <button
                    class="action-btn bulk-view-report"
                    type="button"
                    data-id="${esc(item.candidate_id)}"
                  >
                    View report
                  </button>
                `
                : "—"
            }
          </td>
        </tr>
      `;
    }).join("");

    $("validationPanel").hidden = false;

    $("reportTitle").textContent =
      "Bulk document validation results";

    $("reportSubtitle").textContent =
      `${data.processed_count ?? results.length} processed · ` +
      `${data.success_count ?? 0} successful · ` +
      `${data.failed_count ?? 0} failed`;

    $("reportContent").innerHTML = `
      <div class="validation-summary">
        <div class="validation-stat">
          <b>${esc(data.selected_count ?? results.length)}</b>
          <span>Selected</span>
        </div>

        <div class="validation-stat">
          <b>${esc(data.processed_count ?? results.length)}</b>
          <span>Processed</span>
        </div>

        <div class="validation-stat">
          <b>${esc(data.success_count ?? 0)}</b>
          <span>Successful</span>
        </div>

        <div class="validation-stat">
          <b>${esc(data.failed_count ?? 0)}</b>
          <span>Failed</span>
        </div>
      </div>

      <article class="validation-doc">
        <div class="validation-head">
          <h3>Candidate results</h3>
        </div>

        <div class="table-wrap">
          <table class="validation-table">
            <thead>
              <tr>
                <th>Candidate</th>
                <th>ID</th>
                <th>Result</th>
                <th>Report</th>
              </tr>
            </thead>

            <tbody>
              ${
                rowsHtml ||
                '<tr><td colspan="4">No results returned.</td></tr>'
              }
            </tbody>
          </table>
        </div>
      </article>

      <p class="report-note">
        This process generates document-validation reports only.
        It does not approve candidates or create Odoo employee records.
      </p>
    `;

    $("validationPanel").scrollIntoView({
      behavior: "smooth",
      block: "start"
    });
  }

  // Bulk validation for selected candidates
  async function validateSelectedCandidates() {
    if (
      bulkValidationRunning ||
      selectedCandidateIds.size === 0
    ) {
      return;
    }

    const candidateIds = Array.from(selectedCandidateIds)
      .map(Number)
      .filter((id) => Number.isInteger(id) && id > 0);

    if (!candidateIds.length) {
      alert("Please select at least one real candidate.");
      return;
    }

    bulkValidationRunning = true;

    updateBulkSelectionUI();
    renderTable(allRows());

    $("validationPanel").hidden = false;

    $("reportTitle").textContent =
      "Bulk document validation";

    $("reportSubtitle").textContent =
      `Validating ${candidateIds.length} selected candidate(s). This may take some time.`;

    $("reportContent").innerHTML = `
      <p class="report-empty">
        AWS Bedrock document extraction is running candidate by candidate.
        Please keep this page open.
      </p>
    `;

    $("validationPanel").scrollIntoView({
      behavior: "smooth",
      block: "start"
    });

    try {
      const data = await apiJson(
        "/api/hr/candidates/validate-selected",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json"
          },
          body: JSON.stringify({
            candidate_ids: candidateIds
          })
        }
      );

      selectedCandidateIds.clear();

      renderTable(allRows());
      renderBulkResults(data);

    } catch (err) {
      $("reportTitle").textContent =
        "Bulk document validation";

      $("reportSubtitle").textContent =
        "The batch request could not be completed.";

      $("reportContent").innerHTML = `
        <p class="report-error">
          ${esc(err.message)}
        </p>
      `;

    } finally {
      bulkValidationRunning = false;

      updateBulkSelectionUI();
      renderTable(allRows());
    }
  }

  // Load logged-in HR user
  apiJson("/api/auth/me")
    .then((u) => {
      $("userName").textContent = u.full_name || "HR";
      $("avatar").textContent = initials(u.full_name || "HR");
    })
    .catch(() => {
      location.replace("/login.html");
    });

  // Load candidate records from backend (called again when a notification arrives)
  function loadCandidates() {
  return apiJson("/api/hr/candidates")
        .then((d) => {
      ODOO_URL = String(d.odoo_url || ODOO_URL).replace(/\/$/, "");
      document.querySelectorAll('a[href^="http://localhost:8069"]').forEach((a) => { a.href = ODOO_URL; });
      statuses = Array.isArray(d.statuses)
        ? d.statuses
        : Object.keys(LABEL);

      real = (d.candidates || []).map((c) => ({
        id: c.id,
        name: c.full_name || "Unnamed candidate",
        email: c.email || "",
        position: c.position || "Not assigned yet",
        odooId: c.odoo_employee_id || null,
        status: c.onboarding_status || "registration_pending",
        created: new Date(c.created_at || Date.now()),
        sample: false
      }));

      const validIds = new Set(
        real.map((candidate) => String(candidate.id))
      );

      for (const id of selectedCandidateIds) {
        if (!validIds.has(id)) {
          selectedCandidateIds.delete(id);
        }
      }

      $("statusFilter").innerHTML =
        '<option value="">All statuses</option>' +
        statuses.map((s) => `
          <option value="${esc(s)}">
            ${esc(LABEL[s] || s)}
          </option>
        `).join("");

      $("sampleToggle").checked = real.length < 5;

      render();
    })
    .catch((err) => {
      console.error("Could not load HR candidates:", err);
      location.replace("/login.html");
    });
  }
  loadCandidates();
  window.addEventListener("aarambh:notify", () => loadCandidates());

  // Date display
  $("today").textContent =
    new Date().toLocaleDateString("en-GB", {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric"
    }) + " · Catnip InfoTech Private Limited";

  // Search and filter events
  $("q").addEventListener("input", render);
  $("statusFilter").addEventListener("change", render);
  $("sampleToggle").addEventListener("change", render);

  // Individual Validate Documents button
  $("rows").addEventListener("click", (event) => {
    const button = event.target.closest(".validate-btn");

    if (button) {
      validateCandidate(button.dataset.id, button);
    }
  });

  // Individual candidate checkbox selection
  $("rows").addEventListener("change", (event) => {
    const checkbox = event.target.closest(".candidate-select");

    if (!checkbox) return;

    const id = String(checkbox.dataset.id);

    if (checkbox.checked) {
      selectedCandidateIds.add(id);
    } else {
      selectedCandidateIds.delete(id);
    }

    renderTable(allRows());
  });

  // Select All visible real candidates
  const selectAllCheckbox = $("selectAllCandidates");

  if (selectAllCheckbox) {
    selectAllCheckbox.addEventListener("change", () => {
      const q = $("q").value.trim().toLowerCase();
      const f = $("statusFilter").value;

      const visibleRealCandidates = allRows().filter((r) =>
        !r.sample &&
        (!f || r.status === f) &&
        (
          !q ||
          r.name.toLowerCase().includes(q) ||
          r.email.toLowerCase().includes(q)
        )
      );

      visibleRealCandidates.forEach((candidate) => {
        const id = String(candidate.id);

        if (selectAllCheckbox.checked) {
          selectedCandidateIds.add(id);
        } else {
          selectedCandidateIds.delete(id);
        }
      });

      renderTable(allRows());
    });
  }

  // Validate Selected button
  const validateSelectedBtn = $("validateSelectedBtn");

  if (validateSelectedBtn) {
    validateSelectedBtn.addEventListener(
      "click",
      validateSelectedCandidates
    );
  }

  // View an individual report from bulk results
  $("reportContent").addEventListener("click", (event) => {
    const button = event.target.closest(".bulk-view-report");

    if (!button) return;

    const candidate = real.find(
      (r) => String(r.id) === String(button.dataset.id)
    );

    if (!candidate) return;

    apiJson(
      `/api/hr/candidates/${encodeURIComponent(candidate.id)}/validation`
    )
      .then((report) => {
        renderReport(report, candidate);
      })
      .catch((err) => {
        $("reportContent").innerHTML = `
          <p class="report-error">
            ${esc(err.message)}
          </p>
        `;
      });
  });

  // Close validation report
  $("closeReport").addEventListener("click", () => {
    $("validationPanel").hidden = true;
  });

  // Navigation active state
  document.querySelectorAll(".nav a").forEach((a) =>
    a.addEventListener("click", () => {
      document.querySelectorAll(".nav a").forEach((x) =>
        x.classList.toggle("active", x === a)
      );
    })
  );

  // HR logout
  $("logoutBtn").addEventListener("click", async () => {
    try {
      await fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin"
      });
    } catch (_) {}

    location.replace("/login.html");
  });

})();
