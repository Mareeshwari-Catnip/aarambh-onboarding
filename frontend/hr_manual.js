/* HR page: "Manual review needed" list.
   A field that still mismatches after the candidate re-uploaded appears here. HR opens the ORIGINAL document, writes
   what was checked, and presses Verified. Then HR approves the employee as usual.
   Values from documents are never shown here, only document and field names. */
(function () {
  "use strict";
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function api(url, options) {
    const res = await fetch(url, { credentials: "same-origin", ...(options || {}) });
    let data = null;
    try { data = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) throw new Error((data && data.detail) || `Error ${res.status}`);
    return data;
  }

  function mount() {
    let box = document.getElementById("manualReview");
    if (box) return box;
    const anchor = document.getElementById("candidates");
    if (!anchor) return null;
    box = document.createElement("section");
    box.className = "card";
    box.id = "manualReview";
    box.hidden = true;
    anchor.parentNode.insertBefore(box, anchor);
    return box;
  }

  function render(items) {
    const box = mount();
    if (!box) return;
    if (!items.length) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    box.innerHTML = `
      <h2>Manual review needed</h2>
      <p class="report-note">These details still did not match after the candidate re-uploaded. Open the original document,
        check it yourself, write what you checked, and press <b>Verified</b>. Then approve the employee as usual.</p>
      ${items.map((it) => `
        <article class="validation-doc" data-cid="${esc(it.candidate_id)}" data-doc="${esc(it.document_type)}" data-field="${esc(it.field)}">
          <h3>${esc(it.candidate)} &middot; ${esc(it.document)} &middot; ${esc(it.field_label)}</h3>
          <p class="report-note">Did not match ${esc(it.strikes)} times${it.since ? ` &middot; sent to HR ${esc(it.since)}` : ""}.</p>
          <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
            <a class="btn ghost sm" target="_blank" rel="noopener"
               href="/api/hr/candidates/${esc(it.candidate_id)}/documents/${esc(it.document_type)}/file">Open original document</a>
            <input type="text" class="mr-note" maxlength="180" placeholder="What did you check? (required)"
                   style="flex:1;min-width:220px;padding:8px 10px;border-radius:8px;border:1px solid #2f3d2d;background:#1d1d1d;color:inherit;font:inherit">
            <button type="button" class="action-btn mr-verify">Verified: matches the original</button>
          </div>
          <p class="report-note mr-msg" aria-live="polite"></p>
        </article>`).join("")}`;
  }

  async function load() {
    try {
      const data = await api("/api/hr/manual-review");
      render(data.items || []);
    } catch (e) { /* not HR, or signed out: stay hidden */ }
  }

  document.addEventListener("click", async (event) => {
    const btn = event.target.closest(".mr-verify");
    if (!btn) return;
    const card = btn.closest("article");
    const msg = card.querySelector(".mr-msg");
    const note = card.querySelector(".mr-note").value.trim();
    if (note.length < 5) { msg.textContent = "Write a short note saying what you checked."; return; }
    const title = card.querySelector("h3").textContent;
    if (!window.confirm(`Confirm you checked the ORIGINAL document and this detail is correct?\n\n${title}`)) return;
    btn.disabled = true;
    msg.textContent = "Saving and checking the documents again...";
    try {
      const res = await api(`/api/hr/candidates/${card.dataset.cid}/manual-verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document_type: card.dataset.doc, field: card.dataset.field, note }),
      });
      const s = res.summary;
      msg.textContent = res.revalidated && s
        ? `Verified. Documents now: ${s.matched} matched, ${s.mismatched} mismatched, ${s.missing} missing. You can approve this candidate.`
        : (res.detail || "Verified.");
      setTimeout(load, 1500);
    } catch (e) {
      msg.textContent = e.message;
      btn.disabled = false;
    }
  });

  load();
  setInterval(() => { if (!document.hidden) load(); }, 30000);
})();
