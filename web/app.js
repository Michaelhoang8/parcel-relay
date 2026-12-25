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
const where = (item) => {
  const mm = Number(item.position_mm[2]);
  return `${Math.abs(mm)} mm ${mm < 0 ? "below" : "above"} the middle`;
};
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const labels = {
  queued: "Waiting",
  running: "Sending",
  completed: "All here",
  needs_review: "Needs a person",
  interrupted: "Got cut off",
  cancelled: "Stopped",
  acknowledged: "Heard back",
  unknown: "Never heard back",
  failed: "Couldn’t connect",
  quarantined: "Set aside",
};
const FAULTS = {
  clean: "none",
  none: "none",
  "lost-response": "the reply got lost",
  "receiver-offline": "the other end was off",
  "conflicting-pixels": "the picture was changed",
};
const scenarioLabels = {
  clean: "Nothing went wrong",
  "lost-response": "The reply got lost",
  "receiver-offline": "The other end was off for a moment",
  "conflicting-pixels": "A changed picture with the same ID",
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
        `<button data-slice="${item.instance_number}" aria-label="Picture ${item.instance_number}, ${where(item)}" aria-pressed="${item.instance_number === state.slice}"><img src="/api/images/${item.instance_number}.png?thumbnail=1" alt="" /><span>${item.instance_number}</span></button>`,
    )
    .join("");
  $("#target").innerHTML = items
    .map(
      (item) =>
        `<option value="${item.instance_number}" ${item.instance_number === 4 ? "selected" : ""}>Picture ${item.instance_number}</option>`,
    )
    .join("");
  $("#source-content").innerHTML =
    `<p>There’s no patient. It’s a bundle of gel tubes that people put in an MRI scanner to check that it works.</p>
    <dl class="source-grid"><dt>Collection</dt><dd>RIDER PHANTOM MRI</dd><dt>Scanner</dt><dd>Siemens Espree, August 31, 2008 (T1, flip angle 20)</dd><dt>Size</dt><dd>12 pictures, 512 by 416 dots each, one every 5 mm</dd><dt>Order</dt><dd>Sorted by where they sit in the scanner. The file names are in a different order.</dd><dt>Series ID</dt><dd><code>${escapeHTML(m.series_instance_uid)}</code></dd><dt>File fingerprint</dt><dd class="source-hash">${m.archive.sha256}</dd></dl>
    <h3>How it decides</h3><p>A reply only means a file landed. The app then compares the picture itself with the original. An exact copy is kept on the side. A different picture with the same ID is set aside for a person.</p>
    <h3>Credit</h3><p>${escapeHTML(m.citation)}<br /><a href="${escapeHTML(m.doi)}" target="_blank" rel="noreferrer">The dataset</a>, <a href="${escapeHTML(m.collection_url)}" target="_blank" rel="noreferrer">TCIA collection</a></p><p>Creative Commons Attribution 3.0. The previews and the changed pictures were made here. The publisher hasn’t endorsed this.</p><p><a href="/sources/NOTICE.md">Full credit and terms</a></p>`;
  renderSlice(true);
}

function renderSlice(resetWindow = false) {
  const item = selectedItem();
  if (!item) return;
  $("#slice-heading").textContent = `${state.slice} of 12`;
  $("#position").textContent = where(item);
  $("#selected-uid").textContent = item.sop_instance_uid;
  if (resetWindow) {
    $("#center").value = item.window_center;
    $("#width").value = item.window_width;
    $("#pixel-readout").textContent =
      "Click anywhere to see the number stored there.";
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
  image.alt = `Gel tubes in an MRI scanner, picture ${state.slice}`;
}

function renderLedger() {
  if (!state.source) return;
  const rows = state.run?.reconciliation || [];
  $("#instance-ledger").innerHTML = state.source.items
    .map((item) => {
      const row = rows.find((r) => r.ordinal === item.instance_number);
      let text = "Not sent",
        cls = "";
      if (row?.accepted_file) {
        text = row.acknowledged ? "Safe" : "Safe, but no reply";
        cls = "accepted";
      } else if (row?.quarantined) {
        text = "Set aside";
        cls = "quarantined";
      } else if (row?.attempts) text = "On its way";
      if (row?.duplicates) text += `, sent twice`;
      return `<button class="instance-row" data-slice="${item.instance_number}" aria-label="Picture ${item.instance_number}, ${escapeHTML(text)}" aria-pressed="${item.instance_number === state.slice}"><span class="ordinal">${item.instance_number}</span><span class="receipt ${cls}">${escapeHTML(text)}</span></button>`;
    })
    .join("");
  $("#accepted-count").textContent =
    `${rows.filter((row) => row.accepted_file).length} of 12 safe`;
  const current = rows.find((row) => row.ordinal === state.slice);
  $("#selected-fact").textContent = current
    ? `${plural(current.attempts, "try", "tries")}, ${plural(current.duplicates, "extra copy", "extra copies")}, ${current.quarantined} set aside`
    : "Not sent yet.";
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
    `${accepted} of 12 safe, ${acknowledged} replies, ${state.run.receipts.length} files arrived`;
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
        return `<div class="trace-item rsp ${entry.forwarded ? "" : "drop"}">C-STORE-RSP<span>Status 0x${Number(entry.status).toString(16).padStart(4, "0")}</span><span>${entry.forwarded ? "Passed on" : "Lost on purpose"}</span><span>${entry.elapsed_ms} ms</span></div>`;
      const names = {
        1: "A-ASSOCIATE-RQ",
        2: "A-ASSOCIATE-AC",
        3: "A-ASSOCIATE-RJ",
        5: "A-RELEASE-RQ",
        6: "A-RELEASE-RP",
        7: "A-ABORT",
      };
      return `<div class="trace-item">${names[entry.pdu_type] || "P-DATA"}<span>${entry.direction === "sender-to-receiver" ? "to the hospital" : "back to the scanner"}</span><span>${entry.elapsed_ms} ms</span></div>`;
    })
    .join("");
}

function renderDetails() {
  const content = $("#detail-content");
  if (!state.run) {
    content.innerHTML =
      '<p class="empty">Send the pictures to see what happens to each one.</p>';
    return;
  }
  if (state.tab === "associations") {
    $("#detail-hint").textContent =
      `Picture ${state.slice}, and every message that was sent`;
    const attempts = state.run.attempts.filter(
      (attempt) => attempt.uid === uid(),
    );
    content.innerHTML = attempts.length
      ? attempts
          .map((attempt) => {
            const result = attempt.result;
            return `<article class="attempt"><div class="attempt-title"><strong>Try ${attempt.ordinal}</strong><span>${escapeHTML(labels[attempt.state] || attempt.state)}</span><code>${escapeHTML(attempt.started.slice(11, 23))} UTC</code></div><div><div class="attempt-summary"><span>Hospital replied <strong>${result?.response_observed ? "yes" : "no"}</strong></span><span>Scanner heard it <strong>${result?.response_forwarded ? "yes" : "no"}</strong></span><span>Problem <strong>${escapeHTML(FAULTS[attempt.fault] || attempt.fault)}</strong></span></div>${result ? `<div class="trace">${traceMarkup(result.trace)}</div><details><summary>The full record</summary><pre>${escapeHTML(JSON.stringify(result, null, 2))}</pre></details>` : '<p class="empty">Sending now.</p>'}</div></article>`;
          })
          .join("")
      : '<p class="empty">This one hasn’t been sent.</p>';
  } else if (state.tab === "reconciliation") {
    $("#detail-hint").textContent =
      "What the database says";
    content.innerHTML = `<p class="image-caption">Each ID counts once. Extra copies are kept on the side. <a href="/api/runs/${state.run.run.id}/reconciliation.csv" download>Download this table</a></p><div class="table-scroll"><table><thead><tr><th>Picture</th><th>Tries</th><th>Arrived</th><th>Scanner heard back</th><th>Extra copies</th><th>Set aside</th></tr></thead><tbody>${state.run.reconciliation.map((row) => `<tr><td>${row.ordinal}</td><td class="mono">${row.attempts}</td><td>${row.accepted_file ? "Yes" : "Missing"}</td><td>${row.acknowledged ? "Yes" : "No"}</td><td class="mono">${row.duplicates}</td><td class="mono">${row.quarantined}</td></tr>`).join("")}</tbody></table></div><details><summary>The query behind it</summary><pre>SELECT d.ordinal, d.uid, d.acknowledged, d.accepted_file,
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
      "Pictures that didn’t match what was already there";
    const rows = state.run.receipts.filter(
      (receipt) => receipt.classification === "quarantined",
    );
    content.innerHTML = rows.length
      ? rows
          .map(
            (receipt) =>
              `<article class="quarantine-item"><div><h3>Not the same picture</h3><p>Kept for you to look at</p></div><div><p>${escapeHTML(receipt.detail.reason)}</p><code>ID ${escapeHTML(receipt.uid)}</code><code>Picture fingerprint ${escapeHTML(receipt.detail.pixel_data_sha256 || "unavailable")}</code><code>File ${escapeHTML(receipt.file)}</code><p>Nothing was overwritten. “Carry on” sends the original.</p></div></article>`,
          )
          .join("")
      : '<p class="empty">Nothing was set aside this time.</p>';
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
                `<option value="${run.id}">${escapeHTML(run.specification.title)} (${escapeHTML(labels[run.state])})</option>`,
            )
            .join("")
        : '<option value="">None yet</option>';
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
    `${run.specification.title}: ${scenarioLabels[run.specification.scenario]}`;
  $("#review-revision").textContent =
    `Version ${run.revision}. If someone else saves first, you’ll be told, and your words stay here.`;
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
        `The number here is ${result.stored_value} (row ${row}, column ${column}).`;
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
