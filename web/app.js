"use strict";
const $ = (selector) => document.querySelector(selector);
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
const state = {
  source: null,
  run: null,
  selected: null,
  slice: 1,
  tab: "associations",
  revision: 0,
  reviewRevision: 0,
  busy: false,
  listKey: "",
  pendingSubmission: null,
};
const labels = {
  queued: "Queued",
  running: "Transferring",
  completed: "Completed",
  needs_review: "Review required",
  interrupted: "Interrupted",
  cancelled: "Cancelled",
  acknowledged: "Acknowledged",
  unknown: "Outcome unknown",
  failed: "Association failed",
  quarantined: "Quarantined",
};
const scenarioLabels = {
  clean: "No introduced fault",
  "lost-response": "Successful response suppressed",
  "receiver-offline": "Receiver stopped for one attempt",
  "conflicting-pixels": "Authored same-UID pixel conflict",
};

async function request(url, body) {
  const options =
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        };
  const response = await fetch(url, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `HTTP ${response.status}`);
  return value;
}

function notice(message = "") {
  $("#notice").textContent = message;
}
function modal(id) {
  $(`#${id}`).showModal();
}
function selectedItem() {
  return state.source?.items[state.slice - 1];
}
function uid() {
  return selectedItem()?.sop_instance_uid;
}

function renderSource() {
  const { manifest: m, items } = state.source;
  $("#filmstrip").innerHTML = items
    .map(
      (item) =>
        `<button data-slice="${item.instance_number}" aria-label="Source instance ${item.instance_number}, z ${escapeHTML(item.position_mm[2])} millimetres" aria-pressed="${item.instance_number === state.slice}"><img src="/api/images/${item.instance_number}.png?thumbnail=1" alt="" /><span>${item.instance_number}</span></button>`,
    )
    .join("");
  $("#target").innerHTML = items
    .map(
      (item) =>
        `<option value="${item.instance_number}" ${item.instance_number === 4 ? "selected" : ""}>${item.instance_number} — z ${escapeHTML(item.position_mm[2])} mm</option>`,
    )
    .join("");
  $("#source-content").innerHTML =
    `<p>Scanner-acquired EuroSpin gel-tube physical phantom. Archive “Patient” fields identify a phantom acquisition; this work makes no patient or clinical inference.</p>
    <dl class="source-grid"><dt>Collection</dt><dd>RIDER PHANTOM MRI</dd><dt>Selected series</dt><dd>T1 Flip = 20 · Siemens Espree · 31 August 2008</dd><dt>Complete set</dt><dd>12 / 12 publisher SOP Instance UIDs<br />5,952,656 original DICOM bytes</dd><dt>Pixel profile</dt><dd>512 rows × 416 columns · unsigned 16-bit storage / 12 stored bits<br />0.7421875 mm pixel spacing · 5 mm slice spacing</dd><dt>Ordering</dt><dd>Image position: z −27.5 to 27.5 mm. Archive filenames are not spatially ordered.</dd><dt>Transfer syntax</dt><dd>Explicit VR Little Endian<br /><code>1.2.840.10008.1.2.1</code></dd><dt>Series UID</dt><dd><code>${escapeHTML(m.series_instance_uid)}</code></dd><dt>Source ZIP SHA256</dt><dd class="source-hash">${m.archive.sha256}</dd></dl>
    <h3>Receipt boundaries</h3><p>DCMTK sends and receives the objects. A native C-STORE response is separate from application acceptance. Received file metadata may be reserialized; canonical dataset content and Pixel Data are compared with the pinned source. Valid duplicates remain physical receipts; changed content under an existing UID is quarantined.</p>
    <h3>Attribution &amp; licence</h3><p>${escapeHTML(m.citation)}<br /><a href="${escapeHTML(m.doi)}" target="_blank" rel="noreferrer">Dataset DOI</a> · <a href="${escapeHTML(m.collection_url)}" target="_blank" rel="noreferrer">TCIA collection</a></p><p>Creative Commons Attribution 3.0 Unported. Windowed PNGs are derived previews. Authored fault objects are explicitly marked. No publisher endorsement.</p><p><a href="/sources/NOTICE.md">Full attribution and downstream data terms</a></p>`;
  renderSlice(true);
}

function renderSlice(resetWindow = false) {
  const item = selectedItem();
  if (!item) return;
  $("#slice-heading").textContent = `${state.slice} / 12`;
  $("#position").textContent = `z ${item.position_mm[2]} mm`;
  $("#selected-uid").textContent = item.sop_instance_uid;
  if (resetWindow) {
    $("#center").value = item.window_center;
    $("#width").value = item.window_width;
    $("#pixel-readout").textContent =
      "Select a pixel to inspect its stored value.";
  }
  imageWindow();
  for (const element of document.querySelectorAll("[data-slice]"))
    element.setAttribute(
      "aria-pressed",
      String(Number(element.dataset.slice) === state.slice),
    );
  renderLedger();
  renderDetails();
}

function imageWindow() {
  $("#center-value").textContent = $("#center").value;
  $("#width-value").textContent = $("#width").value;
  const image = $("#phantom");
  image.src = `/api/images/${state.slice}.png?center=${$("#center").value}&width=${$("#width").value}`;
  image.alt = `Scanner-acquired physical gel-tube phantom, source instance ${state.slice}`;
}

function renderLedger() {
  if (!state.source) return;
  const rows = state.run?.reconciliation || [];
  $("#instance-ledger").innerHTML = state.source.items
    .map((item) => {
      const row = rows.find((r) => r.ordinal === item.instance_number);
      let text = "Not transferred",
        cls = "";
      if (row?.accepted_file) {
        text = row.acknowledged ? "Accepted + ACK" : "Accepted · ACK unknown";
        cls = "accepted";
      } else if (row?.quarantined) {
        text = "Quarantined";
        cls = "quarantined";
      } else if (row?.attempts) text = "Awaiting receipt";
      if (row?.duplicates) text += ` · ${row.duplicates} duplicate`;
      return `<button class="instance-row" data-slice="${item.instance_number}" aria-label="Slice ${item.instance_number}, z ${escapeHTML(item.position_mm[2])} millimetres, ${escapeHTML(text)}" aria-pressed="${item.instance_number === state.slice}"><span class="ordinal">${String(item.instance_number).padStart(2, "0")}<span>${escapeHTML(item.position_mm[2])}</span></span><span class="receipt ${cls}">${escapeHTML(text)}</span></button>`;
    })
    .join("");
  $("#accepted-count").textContent =
    `${rows.filter((row) => row.accepted_file).length} / 12 accepted`;
  const current = rows.find((row) => row.ordinal === state.slice);
  $("#selected-fact").textContent = current
    ? `${current.attempts} native association attempt${current.attempts === 1 ? "" : "s"} · ${current.duplicates} valid duplicate${current.duplicates === 1 ? "" : "s"} · ${current.quarantined} quarantined object${current.quarantined === 1 ? "" : "s"}`
    : "Original source object; no transfer receipt selected.";
}

function renderRun() {
  const run = state.run?.run;
  if (!run) return;
  $("#run-title").textContent = run.specification.title;
  $("#run-state").className = `state ${run.state}`;
  $("#run-state").textContent = labels[run.state] || run.state;
  const accepted = state.run.deliveries.filter(
    (row) => row.accepted_file,
  ).length;
  const acknowledged = state.run.deliveries.filter(
    (row) => row.acknowledged,
  ).length;
  $("#run-summary").textContent =
    `${accepted} / 12 accepted · ${acknowledged} / 12 acknowledged · ${state.run.receipts.length} physical receipts`;
  $("#resume").hidden =
    !["needs_review", "interrupted"].includes(run.state) ||
    Boolean(run.cancel_requested);
  $("#cancel").hidden =
    !["queued", "running"].includes(run.state) || Boolean(run.cancel_requested);
  $("#resume").disabled = $("#resume").hidden;
  $("#cancel").disabled = $("#cancel").hidden;
  $("#review-open").disabled = false;
  const terminal = !["queued", "running"].includes(run.state);
  $("#export").classList.toggle("disabled", !terminal);
  $("#export").setAttribute("aria-disabled", String(!terminal));
  $("#export").href = `/api/runs/${run.id}/export`;
  $("#export").download = `parcel-relay-${run.id}.json`;
  renderLedger();
  renderDetails();
}

function traceMarkup(trace) {
  return trace
    .filter((entry) => entry.kind || entry.pdu_type !== 4)
    .map((entry) => {
      if (entry.kind)
        return `<div class="trace-item rsp ${entry.forwarded ? "" : "drop"}">C-STORE-RSP<span>Status 0x${Number(entry.status).toString(16).padStart(4, "0")}</span><span>${entry.forwarded ? "Forwarded to SCU" : "Suppressed by fixture"}</span><span>${entry.elapsed_ms} ms</span></div>`;
      const names = {
        1: "A-ASSOCIATE-RQ",
        2: "A-ASSOCIATE-AC",
        3: "A-ASSOCIATE-RJ",
        5: "A-RELEASE-RQ",
        6: "A-RELEASE-RP",
        7: "A-ABORT",
      };
      return `<div class="trace-item">${names[entry.pdu_type] || "P-DATA"}<span>${entry.direction === "sender-to-receiver" ? "SCU → SCP" : "SCP → SCU"}</span><span>${entry.elapsed_ms} ms</span></div>`;
    })
    .join("");
}

function renderDetails() {
  const content = $("#detail-content");
  if (!state.run) {
    content.innerHTML =
      '<p class="empty">Start a native transfer to inspect receiver files and association receipts.</p>';
    return;
  }
  if (state.tab === "associations") {
    $("#detail-hint").textContent =
      `Spatial instance ${state.slice} · actual observed DICOM PDUs`;
    const attempts = state.run.attempts.filter(
      (attempt) => attempt.uid === uid(),
    );
    content.innerHTML = attempts.length
      ? attempts
          .map((attempt) => {
            const result = attempt.result;
            return `<article class="attempt"><div class="attempt-title"><strong>Attempt ${attempt.ordinal}</strong><span>${escapeHTML(labels[attempt.state] || attempt.state)}</span><code>${escapeHTML(attempt.started.slice(11, 23))} UTC</code></div><div><div class="attempt-summary"><span>Native exit <strong>${result ? result.returncode : "pending"}</strong></span><span>C-STORE response <strong>${result?.response_observed ? "observed" : "not observed"}</strong></span><span>Forwarded <strong>${result?.response_forwarded ? "yes" : "no"}</strong></span><span>Fixture <strong>${escapeHTML(attempt.fault)}</strong></span></div>${result ? `<div class="trace">${traceMarkup(result.trace)}</div><details><summary>Complete bounded PDU trace and process receipt</summary><pre>${escapeHTML(JSON.stringify(result, null, 2))}</pre></details>` : '<p class="empty">Native association in progress.</p>'}</div></article>`;
          })
          .join("")
      : '<p class="empty">This instance has no association attempt yet.</p>';
  } else if (state.tab === "reconciliation") {
    $("#detail-hint").textContent =
      "Actual SQLite projection · source UID / received file / sender ACK";
    content.innerHTML = `<p class="image-caption">Accepted objects are unique by SOP Instance UID. Physical duplicates are retained separately. <a href="/api/runs/${state.run.run.id}/reconciliation.csv" download>Download query result CSV</a></p><div class="table-scroll"><table><thead><tr><th>Slice</th><th>Native attempts</th><th>Application receipt</th><th>Sender ACK</th><th>Duplicate files</th><th>Quarantined</th></tr></thead><tbody>${state.run.reconciliation.map((row) => `<tr><td>${row.ordinal}</td><td class="mono">${row.attempts}</td><td>${row.accepted_file ? "Accepted" : "Missing"}</td><td>${row.acknowledged ? "Confirmed" : "Unconfirmed"}</td><td class="mono">${row.duplicates}</td><td class="mono">${row.quarantined}</td></tr>`).join("")}</tbody></table></div><details><summary>Reconciliation SQL</summary><pre>SELECT d.ordinal, d.uid, d.acknowledged, d.accepted_file,
  (SELECT count(*) FROM attempts a
   WHERE a.run_id = d.run_id AND a.uid = d.uid) AS attempts,
  (SELECT count(*) FROM receipts r
   WHERE r.run_id = d.run_id AND r.uid = d.uid
     AND r.classification = 'duplicate') AS duplicates,
  (SELECT count(*) FROM receipts r
   WHERE r.run_id = d.run_id AND r.uid = d.uid
     AND r.classification = 'quarantined') AS quarantined
FROM deliveries d WHERE d.run_id = ? ORDER BY d.ordinal;</pre></details>`;
  } else {
    $("#detail-hint").textContent =
      "Received objects excluded from the accepted UID projection";
    const rows = state.run.receipts.filter(
      (receipt) => receipt.classification === "quarantined",
    );
    content.innerHTML = rows.length
      ? rows
          .map(
            (receipt) =>
              `<article class="quarantine-item"><div><h3>Content conflict</h3><p>Native receipt retained</p></div><div><p>${escapeHTML(receipt.detail.reason)}</p><code>SOP UID ${escapeHTML(receipt.uid)}</code><code>Received pixel SHA256 ${escapeHTML(receipt.detail.pixel_data_sha256 || "unavailable")}</code><code>Received file ${escapeHTML(receipt.file)}</code><p>No accepted object is overwritten. Resume sends the unchanged source object.</p></div></article>`,
          )
          .join("")
      : '<p class="empty">No received objects are quarantined in this transfer.</p>';
  }
}

async function refresh() {
  if (state.busy) return;
  state.busy = true;
  const revision = state.revision;
  try {
    const list = await request("/api/runs");
    if (revision !== state.revision) return;
    const listKey = JSON.stringify(list.runs);
    if (listKey !== state.listKey) {
      state.listKey = listKey;
      $("#history").innerHTML = list.runs.length
        ? list.runs
            .map(
              (run) =>
                `<option value="${run.id}">${escapeHTML(run.specification.title)} · ${escapeHTML(labels[run.state])}</option>`,
            )
            .join("")
        : '<option value="">No transfers yet</option>';
    }
    if (!state.selected && list.runs.length) state.selected = list.runs[0].id;
    $("#history").value = state.selected || "";
    if (state.selected) {
      const selected = state.selected;
      const snapshot = await request(`/api/runs/${selected}`);
      if (revision !== state.revision || selected !== state.selected) return;
      if (JSON.stringify(snapshot) !== JSON.stringify(state.run)) {
        state.run = snapshot;
        renderRun();
      }
    }
  } catch (error) {
    if (revision === state.revision) notice(error.message);
  } finally {
    state.busy = false;
  }
}

async function choose(ident) {
  state.revision += 1;
  state.selected = ident;
  state.run = null;
  notice();
  const revision = state.revision;
  try {
    const snapshot = await request(`/api/runs/${ident}`);
    if (revision !== state.revision) return;
    state.run = snapshot;
    $("#history").value = ident;
    renderRun();
  } catch (error) {
    if (revision === state.revision) notice(error.message);
  }
}

document.addEventListener("click", (event) => {
  const close = event.target.closest("[data-close]");
  if (close) $(`#${close.dataset.close}`).close();
  const slice = event.target.closest("[data-slice]");
  if (slice) {
    state.slice = Number(slice.dataset.slice);
    renderSlice(true);
  }
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    state.tab = tab.dataset.tab;
    for (const node of document.querySelectorAll("[data-tab]"))
      node.setAttribute("aria-selected", String(node === tab));
    renderDetails();
  }
});
$("#history").addEventListener("change", (event) => choose(event.target.value));
$("#source-open").addEventListener("click", () => modal("source-dialog"));
$("#new-open").addEventListener("click", () => {
  $("#new-error").textContent = "";
  modal("new-dialog");
});
$("#new-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget,
    button = form.querySelector('[type="submit"]');
  button.disabled = true;
  try {
    const data = new FormData(form);
    const specification = {
      title: data.get("title"),
      scenario: data.get("scenario"),
      target: Number(data.get("target")),
    };
    if (
      !state.pendingSubmission ||
      JSON.stringify(state.pendingSubmission.specification) !==
        JSON.stringify(specification)
    ) {
      state.pendingSubmission = {
        request_key: crypto.randomUUID(),
        specification,
      };
    }
    const result = await request("/api/runs", state.pendingSubmission);
    state.pendingSubmission = null;
    $("#new-dialog").close();
    await choose(result.id);
    await refresh();
  } catch (error) {
    $("#new-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
for (const action of ["resume", "cancel"])
  $("#" + action).addEventListener("click", async () => {
    const selected = state.selected;
    try {
      await request(`/api/runs/${selected}/${action}`, {});
      if (selected === state.selected) {
        notice();
        await choose(selected);
      }
    } catch (error) {
      notice(error.message);
    }
  });
function loadReview() {
  if (!state.run) return;
  const run = state.run.run,
    form = $("#review-form");
  state.reviewRevision = run.revision;
  form.elements.classification.value = run.classification;
  form.elements.note.value = run.note;
  $("#review-context").textContent =
    `${run.specification.title} · ${scenarioLabels[run.specification.scenario]}`;
  $("#review-revision").textContent =
    `Saved revision ${run.revision}. Updates use a revision check; a concurrent change will preserve your input and reject this save.`;
  $("#review-error").textContent = "";
  form.dataset.run = run.id;
}
$("#review-open").addEventListener("click", () => {
  loadReview();
  modal("review-dialog");
});
$("#review-reload").addEventListener("click", async () => {
  const id = $("#review-form").dataset.run;
  if (id === state.selected) {
    await choose(id);
    loadReview();
  }
});
$("#review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget,
    button = form.querySelector('[type="submit"]');
  const data = new FormData(form),
    ident = form.dataset.run;
  button.disabled = true;
  try {
    await request(`/api/runs/${ident}/review`, {
      revision: state.reviewRevision,
      classification: data.get("classification"),
      note: data.get("note"),
    });
    $("#review-dialog").close();
    if (ident === state.selected) await choose(ident);
  } catch (error) {
    $("#review-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
let imageTimer;
for (const id of ["center", "width"])
  $("#" + id).addEventListener("input", () => {
    clearTimeout(imageTimer);
    imageTimer = setTimeout(imageWindow, 60);
  });
$("#reset-window").addEventListener("click", () => renderSlice(true));
$("#phantom").addEventListener("click", async (event) => {
  const image = event.currentTarget,
    rect = image.getBoundingClientRect();
  const scale = Math.min(rect.width / 416, rect.height / 512);
  const x = event.clientX - rect.left - (rect.width - 416 * scale) / 2;
  const y = event.clientY - rect.top - (rect.height - 512 * scale) / 2;
  const column = Math.floor(x / scale),
    row = Math.floor(y / scale),
    slice = state.slice;
  if (row < 0 || row >= 512 || column < 0 || column >= 416) return;
  try {
    const result = await request(
      `/api/sample/${slice}?row=${row}&column=${column}`,
    );
    if (slice === state.slice)
      $("#pixel-readout").textContent =
        `Row ${row} · column ${column} · stored ${result.stored_value} · bytes ${result.little_endian_bytes} (LE)`;
  } catch (error) {
    notice(error.message);
  }
});
document.addEventListener("keydown", (event) => {
  if (
    document.querySelector("dialog[open]") ||
    /INPUT|TEXTAREA|SELECT/.test(event.target.tagName)
  )
    return;
  if (["ArrowUp", "ArrowDown"].includes(event.key)) {
    event.preventDefault();
    state.slice = Math.max(
      1,
      Math.min(12, state.slice + (event.key === "ArrowDown" ? 1 : -1)),
    );
    renderSlice(true);
  }
});
(async () => {
  try {
    state.source = await request("/api/source");
    renderSource();
    await refresh();
  } catch (error) {
    notice(error.message);
  }
  setInterval(() => {
    if (!document.hidden) refresh();
  }, 900);
})();
