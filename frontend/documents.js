
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[c]));

  const OK_EXT = ["pdf", "jpg", "jpeg", "png"];
  const KIND = {
    "application/pdf": "PDF",
    "image/jpeg": "JPG",
    "image/png": "PNG"
  };

  let cfg = { types: [], max_mb: 5, locked: false };
  const docs = {};
  const busy = {};
  const errors = {};
  let pickerKey = null;

  const fmtSize = (b) =>
    b < 1048576
      ? `${Math.max(1, Math.round(b / 1024))} KB`
      : `${(b / 1048576).toFixed(1)} MB`;

  const fmtTime = (iso) =>
    new Date(iso).toLocaleString("en-GB", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit"
    });

  const toLogin = () => location.replace("/login.html");

  // ---------- rendering ----------

  function cardHtml(t) {
    const d = docs[t.key];
    let body;

    if (busy[t.key]) {
      body = `
        <div class="up-progress">
          <div class="meter">
            <i style="width:${busy[t.key].pct}%"></i>
          </div>
          <span>Uploading… ${busy[t.key].pct}%</span>
        </div>`;
    } else if (d) {
      body = `
        <div class="file-row">
          <span class="file-ico">${KIND[d.mime] || "FILE"}</span>
          <div class="file-meta">
            <b title="${esc(d.original_name)}">${esc(d.original_name)}</b>
            <span>${fmtSize(d.size_bytes)} · uploaded ${fmtTime(d.uploaded_at)}</span>
          </div>
        </div>

        ${d.review_status === "pending_review"
          ? `<p class="note">This document is awaiting HR review. If you change it, HR will be asked to review the latest version.</p>`
          : ""}

        <div class="file-actions">
          <a class="btn ghost sm"
             href="/api/documents/${t.key}/file"
             target="_blank"
             rel="noopener">View</a>

          <button type="button"
                  class="btn ghost sm"
                  data-act="replace"
                  data-key="${t.key}">Replace</button>

          <button type="button"
                  class="link-btn"
                  data-act="remove"
                  data-key="${t.key}">Remove</button>
        </div>`;
    } else {
      body = `
        <div class="dropzone"
             data-act="pick"
             data-key="${t.key}"
             tabindex="0"
             role="button"
             aria-label="Upload ${esc(t.label)}">

          <svg viewBox="0 0 24 24">
            <path d="M12 16V4M7 9l5-5 5 5"/>
            <path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>
          </svg>

          <b>Drag and drop a file here</b>
          <span>or <u>browse</u> · PDF, JPG or PNG · up to ${cfg.max_mb} MB</span>
        </div>`;
    }

    return `
      <article class="doc ${d ? "is-done" : ""}" data-key="${t.key}">
        <header>
          <h3>${esc(t.label)}</h3>
          <span class="req-tag ${t.required ? "" : "opt"}">
            ${t.required ? "Required" : "Optional"}
          </span>
        </header>

        ${t.help ? `<p class="doc-help">${esc(t.help)}</p>` : ""}
        ${body}
        <small class="error">${esc(errors[t.key] || "")}</small>
      </article>`;
  }

  function render() {
    const groups = [];

    cfg.types.forEach((t) => {
      let g = groups.find((x) => x.name === t.group);

      if (!g) {
        groups.push(g = { name: t.group, items: [] });
      }

      g.items.push(t);
    });

    $("docList").innerHTML = groups.map((g) => `
      <div class="doc-group">
        <h3 class="group-title">${esc(g.name)}</h3>
        <div class="doc-cards">
          ${g.items.map(cardHtml).join("")}
        </div>
      </div>
    `).join("");

    const req = cfg.types.filter((t) => t.required);
    const done = req.filter((t) => docs[t.key]).length;

    $("sumText").textContent =
      `${done} of ${req.length} required uploaded`;

    $("sumBar").style.width =
      (req.length ? (done / req.length) * 100 : 0) + "%";

    $("maxMb").textContent = cfg.max_mb;
    $("lockBanner").hidden = !cfg.locked;
    $("submitCard").hidden = cfg.locked;

    $("submitDocs").disabled =
      !(done === req.length && $("confirm").checked);
  }

  // ---------- upload ----------

  function fail(key, msg) {
    errors[key] = msg;
    render();
  }

  function upload(key, file) {
    errors[key] = "";

    const ext = (file.name.split(".").pop() || "").toLowerCase();

    if (!OK_EXT.includes(ext)) {
      return fail(key, "Unsupported file type. Upload a PDF, JPG or PNG.");
    }

    if (file.size === 0) {
      return fail(key, "The file is empty.");
    }

    if (file.size > cfg.max_mb * 1048576) {
      return fail(
        key,
        `File is too large (${fmtSize(file.size)}). Maximum size is ${cfg.max_mb} MB.`
      );
    }

    busy[key] = { pct: 0 };
    render();

    const xhr = new XMLHttpRequest();

    xhr.open("PUT", `/api/documents/${key}`);
    xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    xhr.setRequestHeader("Content-Type", "application/octet-stream");

    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;

      busy[key].pct = Math.round((e.loaded / e.total) * 100);

      const bar = document.querySelector(
        `.doc[data-key="${key}"] .meter i`
      );

      if (bar) {
        bar.style.width = busy[key].pct + "%";
      }
    };

    xhr.onload = () => {
      delete busy[key];

      let body = {};

      try {
        body = JSON.parse(xhr.responseText);
      } catch (_) {}

      if (xhr.status === 401) {
        return toLogin();
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        docs[key] = body;

        if (body.review_status === "pending_review") {
          errors[key] =
            "Document updated. An HR review alert has been queued for the latest version.";
        }
      } else {
        errors[key] = body.detail || "Upload failed. Please try again.";
      }

      render();
    };

    xhr.onerror = () => {
      delete busy[key];
      fail(key, "Cannot reach the server. Check that the backend is running.");
    };

    xhr.send(file);
  }

  // ---------- remove document ----------

  async function removeDoc(key) {
    const label =
      cfg.types.find((t) => t.key === key)?.label || "this document";

    if (!window.confirm(
      `Remove ${label}? If it has been submitted, an HR review alert will be created.`
    )) {
      return;
    }

    errors[key] = "";

    try {
      const r = await fetch(`/api/documents/${key}`, {
        method: "DELETE",
        credentials: "same-origin"
      });

      if (r.status === 401) {
        return toLogin();
      }

      if (r.ok) {
        delete docs[key];

        const result = await r.json().catch(() => ({}));

        if (result.hr_review_required) {
          errors[key] =
            "Document removed. An HR review alert has been queued for this removed document.";
        }
      } else {
        const body = await r.json().catch(() => ({}));
        errors[key] = body.detail || "Could not remove the file.";
      }
    } catch (_) {
      errors[key] = "Cannot reach the server.";
    }

    render();
  }

  // ---------- events ----------

  const picker = $("picker");

  picker.addEventListener("change", () => {
    if (picker.files[0] && pickerKey) {
      upload(pickerKey, picker.files[0]);
    }

    picker.value = "";
  });

  const openPicker = (key) => {
    pickerKey = key;
    picker.click();
  };

  $("docList").addEventListener("click", (e) => {
    const el = e.target.closest("[data-act]");

    if (!el) return;

    const key = el.dataset.key;

    if (el.dataset.act === "pick" ||
        el.dataset.act === "replace") {
      openPicker(key);
    }

    if (el.dataset.act === "remove") {
      removeDoc(key);
    }
  });

  $("docList").addEventListener("keydown", (e) => {
    const el = e.target.closest('[data-act="pick"]');

    if (el && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      openPicker(el.dataset.key);
    }
  });

  ["dragover", "dragenter"].forEach((t) => {
    $("docList").addEventListener(t, (e) => {
      const z = e.target.closest(".dropzone");

      if (z) {
        e.preventDefault();
        z.classList.add("over");
      }
    });
  });

  $("docList").addEventListener("dragleave", (e) => {
    const z = e.target.closest(".dropzone");

    if (z) {
      z.classList.remove("over");
    }
  });

  $("docList").addEventListener("drop", (e) => {
    const z = e.target.closest(".dropzone");

    if (!z) return;

    e.preventDefault();
    z.classList.remove("over");

    if (e.dataTransfer.files[0]) {
      upload(z.dataset.key, e.dataTransfer.files[0]);
    }
  });

  ["dragover", "drop"].forEach((t) => {
    window.addEventListener(t, (e) => {
      if (!e.target.closest(".dropzone")) {
        e.preventDefault();
      }
    });
  });

  $("confirm").addEventListener("change", render);

  // ---------- submit documents ----------

  $("submitDocs").addEventListener("click", async () => {
    $("submitError").textContent = "";
    $("submitDocs").disabled = true;

    try {
      const r = await fetch("/api/documents/submit", {
        method: "POST",
        credentials: "same-origin"
      });

      if (r.status === 401) {
        return toLogin();
      }

      const body = await r.json();

      if (r.ok) {
        cfg.locked = true;
        render();

        $("successPanel").hidden = false;
        $("successPanel").scrollIntoView({
          behavior: "smooth",
          block: "center"
        });
      } else {
        $("submitError").textContent =
          body.detail || "Could not submit. Please try again.";

        render();
      }
    } catch (_) {
      $("submitError").textContent = "Cannot reach the server.";
      render();
    }
  });

  // ---------- logout ----------

  $("logoutBtn").addEventListener("click", async () => {
    try {
      await fetch("/api/auth/logout", {
        method: "POST",
        credentials: "same-origin"
      });
    } catch (_) {}

    toLogin();
  });

  // ---------- load user ----------

  fetch("/api/auth/me", { credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : Promise.reject()))
    .then((u) => {
      $("userName").textContent = u.full_name;

      $("avatar").textContent = u.full_name
        .split(" ")
        .map((w) => w[0])
        .slice(0, 2)
        .join("")
        .toUpperCase();
    })
    .catch(toLogin);

  // ---------- load documents ----------

  fetch("/api/documents", { credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : Promise.reject()))
    .then((d) => {
      cfg = d;

      d.documents.forEach((x) => {
        docs[x.key] = x;
      });

      render();
    })
    .catch(toLogin);

})();
