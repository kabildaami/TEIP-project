"use strict";
let reports = [],
  items = [],
  current = null,
  kind = "",
  selectedReports = new Set(),
  jobTimer = null;
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const enc = encodeURIComponent;
function escapeHTML(s) {
  return String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
}
function toast(s) {
  const t = $("#toast");
  t.textContent = s;
  t.hidden = false;
  setTimeout(() => (t.hidden = true), 3500);
}
function show(id) {
  document.getElementById(id).hidden = false;
}
let activeParseJob = null,
  cancelInFlight = false;
function hide(id) {
  if (id === "jobModal" && activeParseJob) {
    cancelParse(activeParseJob);
    return;
  }
  document.getElementById(id).hidden = true;
}
async function cancelParse(id) {
  if (cancelInFlight) return;
  cancelInFlight = true;
  $("#jobStatus").textContent = "Canceling and cleaning partial pages…";
  $("#pdfPageState").textContent = "Stopping after current page…";
  try {
    let canceled;
    try {
      canceled = await req("/api/jobs/" + enc(id) + "/cancel", {
        method: "POST",
      });
    } catch (error) {
      if (!/404|not found/i.test(error.message)) throw error;
      try {
        canceled = await req("/api/parse/cancel/" + enc(id), {
          method: "POST",
        });
      } catch (fallbackError) {
        if (/404|not found/i.test(fallbackError.message))
          throw new Error(
            "Cancellation endpoint unavailable. Restart python run_app.py with the updated teip_app/app.py; parsing may still be running.",
          );
        throw fallbackError;
      }
    }
    for (let i = 0; i < 120; i++) {
      const state = await req("/api/jobs/" + enc(id));
      if (["canceled", "success", "error"].includes(state.status)) {
        activeParseJob = null;
        if (jobTimer) {
          clearInterval(jobTimer);
          jobTimer = null;
        }
        document.getElementById("jobModal").hidden = true;
        toast(
          state.status === "canceled"
            ? "PDF parsing canceled"
            : "Parsing " + state.status,
        );
        refresh();
        break;
      }
      await new Promise((r) => setTimeout(r, 500));
    }
  } catch (e) {
    toast("Cancel request failed: " + e.message);
    $("#pdfPageState").textContent =
      "Cancellation not confirmed — " + e.message;
  } finally {
    cancelInFlight = false;
  }
}
function syncReports() {
  const opts = $("#reportOptions");
  opts.innerHTML = reports
    .map(
      (r) =>
        `<label class="reportOption"><input type="checkbox" data-report="${escapeHTML(r.id)}" ${selectedReports.has(r.id) ? "checked" : ""}><span class="fakeBox"></span><span>${escapeHTML(r.label)}</span><small>${r.figures + r.tables}</small></label>`,
    )
    .join("");
  $$("#reportOptions input").forEach(
    (ch) =>
      (ch.onchange = () => {
        ch.checked
          ? selectedReports.add(ch.dataset.report)
          : selectedReports.delete(ch.dataset.report);
        syncReports();
        load();
      }),
  );
  $("#reportChips").innerHTML = [...selectedReports]
    .map(
      (r) =>
        `<span class="chip">${escapeHTML("steg_" + r.split("_")[3])}<button type="button" data-remove="${escapeHTML(r)}" aria-label="Remove report">×</button></span>`,
    )
    .join("");
  $$("#reportChips [data-remove]").forEach(
    (b) =>
      (b.onclick = () => {
        selectedReports.delete(b.dataset.remove);
        syncReports();
        load();
      }),
  );
  $("#selectedNumber").textContent = selectedReports.size
    ? String(selectedReports.size)
    : "All";
  $$(".sideReport").forEach((x) =>
    x.classList.toggle("active", selectedReports.has(x.dataset.report)),
  );
}
async function refresh() {
  try {
    reports = await req("/api/reports");
    selectedReports = new Set(
      [...selectedReports].filter((r) => reports.some((x) => x.id === r)),
    );
    $("#reportSidebar").innerHTML = reports
      .map(
        (r) =>
          `<div class="sideReport" data-report="${escapeHTML(r.id)}">${escapeHTML(r.label)}<span>${r.figures + r.tables}</span></div>`,
      )
      .join("");
    $("#newReportList").innerHTML = reports
      .filter((r) => r.pdf_present)
      .map(
        (r) =>
          `<option value="${escapeHTML(r.id)}">${escapeHTML(r.label)}${r.parsed ? "" : " (not parsed)"}</option>`,
      )
      .join("");
    $$(".sideReport").forEach(
      (el) =>
        (el.onclick = () => {
          selectedReports.has(el.dataset.report)
            ? selectedReports.delete(el.dataset.report)
            : selectedReports.add(el.dataset.report);
          syncReports();
          load();
        }),
    );
    syncReports();
    await load();
  } catch (e) {
    $("#content").innerHTML =
      `<div class="placeholder">Unable to load visual library: ${escapeHTML(e.message)}</div>`;
  }
}
async function load() {
  let q = $("#search").value.trim(),
    data = await req("/api/visuals?" + new URLSearchParams({ kind, q }));
  items = selectedReports.size
    ? data.items.filter((i) => selectedReports.has(i.report))
    : data.items;
  $("#totalCount").textContent = items.length;
  $("#figCount").textContent = items.filter((i) => i.kind === "figure").length;
  $("#tabCount").textContent = items.filter((i) => i.kind === "table").length;
  render();
}
function render() {
  let html = "";
  for (let type of ["figure", "table"]) {
    const arr = items.filter((i) => i.kind === type);
    if (!arr.length) continue;
    const label = type === "figure" ? "Figures" : "Tables";
    html +=
      `<div class="sectionHead"><h2>${label}</h2><span>${arr.length} items</span></div><div class="visualGrid">` +
      arr
        .map((v, i) => {
          let idx = items.indexOf(v);
          return `<article class="visualCard"><div class="visualImg"><img loading="lazy" src="${v.url}" alt="${escapeHTML(v.title)}"><span class="imageBadge">${type}</span><div class="hoverTools"><button data-action="preview" data-id="${idx}">Preview ↗</button><button data-action="extract" data-id="${idx}">Extract CSV ↗</button></div></div><div class="visualText"><div title="${escapeHTML(v.title)}" class="visualTitle">${escapeHTML(v.title)}</div><div class="visualMeta"><span class="reportTag">${escapeHTML(v.short_report)}</span><span>Page ${v.page ?? "—"}</span><span class="${v.status === "success" ? "statusDone" : "statusPending"}">${v.status === "success" ? "● Analyzed" : "○ Pending"}</span></div><button class="cardAction" data-action="extract" data-id="${idx}">Extract CSV →</button></div></article>`;
        })
        .join("") +
      "</div>";
  }
  $("#content").innerHTML =
    html ||
    '<div class="placeholder"><strong>No visuals match this search.</strong><br><br>Select another report, change the type filter, or use New PDF to prepare a new report.</div>';
  $$("#content [data-action]").forEach(
    (el) =>
      (el.onclick = () => {
        let v = items[Number(el.dataset.id)];
        if (el.dataset.action === "preview") preview(v);
        if (el.dataset.action === "extract") extract(v);
        if (el.dataset.action === "download") extract(v);
      }),
  );
}
function preview(v) {
  current = v;
  $("#previewSource").textContent =
    v.short_report + " · " + v.kind.toUpperCase() + " · PAGE " + v.page;
  $("#previewTitle").textContent = v.title;
  $("#previewImg").src = v.url;
  $("#previewDownload").href = v.url;
  $("#previewDownload").download = v.name;
  $("#previewCsv").hidden = true;
  show("previewModal");
}
async function download(v) {
  let res = await fetch(v.csv_url);
  if (!res.ok) {
    toast("CSV not yet available. Click Extract CSV first.");
    return;
  }
  let b = await res.blob();
  let url = URL.createObjectURL(b);
  let a = document.createElement("a");
  a.href = url;
  a.download = v.kind + "_" + v.short_report + "_p" + v.page + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function updateJobPanel(j, after) {
  const parsing = j.action === "prepare";
  const panel = $("#jobModal .jobDialog");
  panel.classList.toggle("isPdfParse", parsing);
  $("#pdfParseView").hidden = !parsing;
  $("#jobStatus").textContent = j.message || j.status;
  if (parsing) {
    const total = Number(j.pages_total ?? j.total ?? 0),
      completed = Number(j.pages_completed ?? j.completed ?? 0);
    const pct = total
      ? Math.min(100, Math.round((completed * 100) / total))
      : 0;
    $("#pdfPageCount").textContent = total
      ? `${completed} / ${total} pages parsed`
      : "Opening document…";
    $("#pdfPageDetail").textContent = total
      ? `Processed ${completed} of ${total} PDF pages`
      : "Reading page count…";
    $("#pdfPercent").textContent = pct + "%";
    $("#pdfProgressFill").style.width = pct + "%";
    $(".pdfProgressTrack").setAttribute("aria-valuenow", String(pct));
    $("#pdfPageState").textContent =
      j.status === "success"
        ? "All pages ready"
        : j.status === "canceled"
          ? "PDF parsing canceled"
          : j.phase === "canceling"
            ? "Stopping after current page…"
            : j.status === "error"
              ? "Parsing interrupted"
              : j.page_status === "cached"
                ? "Reusing an already parsed page"
                : "Rendering pages and recovering text";
    const eta = j.eta_seconds;
    $("#pdfEta").textContent =
      j.status === "success"
        ? "Completed"
        : Number.isFinite(eta) && eta >= 0
          ? `≈ ${eta >= 60 ? Math.ceil(eta / 60) + " min" : Math.ceil(eta) + " sec"} remaining`
          : "Estimating remaining time…";
  } else {
    $("#jobLog").textContent =
      (j.logs || []).slice(-130).join("\n") || "Working…";
    $("#jobLog").scrollTop = $("#jobLog").scrollHeight;
  }
  if (
    j.status === "success" ||
    j.status === "error" ||
    j.status === "canceled"
  ) {
    if (parsing) activeParseJob = null;
    if (jobTimer) {
      clearInterval(jobTimer);
      jobTimer = null;
    }
    $(".progress").className =
      "progress " + (j.status === "success" ? "done" : "error");
    if (parsing && j.status === "error") {
      $("#pdfPageState").textContent = j.message || "Parsing failed";
    }
    if (j.status === "error") toast(j.message || "Processing failed");
    if (j.status === "success") {
      toast("Completed");
      refresh();
      if (after) {
        $("#jobOpen").hidden = false;
        $("#jobOpen").onclick = () =>
          (window.location.href = "/parse_visuals/" + enc(after) + "/");
      }
    }
  }
}
async function watchJob(job, title, after) {
  hide("newModal");
  hide("previewModal");
  show("jobModal");
  activeParseJob = job.action === "prepare" ? job.id : null;
  $("#jobTitle").textContent = title;
  $("#jobOpen").hidden = true;
  $(".progress").className = "progress";
  $("#jobModal .jobDialog").classList.toggle(
    "isPdfParse",
    job.action === "prepare",
  );
  $("#pdfParseView").hidden = job.action !== "prepare";
  if (jobTimer) clearInterval(jobTimer);
  const poll = async () => {
    try {
      let j = await req("/api/jobs/" + job.id);
      updateJobPanel(j, after);
    } catch (e) {
      toast(e.message);
    }
  };
  jobTimer = setInterval(poll, 1000);
  await poll();
}
async function run(url, title, after) {
  try {
    const job = await req(url, { method: "POST" });
    await watchJob(job, title, after);
  } catch (e) {
    toast(e.message);
  }
}
async function extract(v) {
  try {
    const job = await req(
      `/api/jobs/extract-one/${enc(v.report)}/${v.kind}/${enc(v.name)}`,
      { method: "POST" },
    );
    await watchJob(job, "Extract · " + v.title);
    const id = job.id;
    const awaitCsv = async () => {
      for (let i = 0; i < 360; i++) {
        const state = await req("/api/jobs/" + enc(id));
        if (state.status === "success") {
          const link = document.createElement("a");
          link.href = state.download_url || v.csv_url;
          link.download = "";
          document.body.appendChild(link);
          link.click();
          link.remove();
          return;
        }
        if (["error", "canceled"].includes(state.status)) return;
        await new Promise((r) => setTimeout(r, 1000));
      }
    };
    awaitCsv().catch((e) => toast(e.message));
  } catch (e) {
    toast(e.message);
  }
}
$("#previewExtract").onclick = () => current && extract(current);
$("#refresh").onclick = refresh;
let wait;
$("#search").oninput = () => {
  clearTimeout(wait);
  wait = setTimeout(load, 180);
};
$$("#typeFilter button").forEach(
  (btn) =>
    (btn.onclick = () => {
      $$("#typeFilter button").forEach((b) =>
        b.classList.toggle("selected", b === btn),
      );
      kind = btn.dataset.kind;
      load();
    }),
);
$("#reportPicker").onclick = () => {
  let open = $("#reportDropdown").hidden;
  $("#reportDropdown").hidden = !open;
  $("#reportPicker").setAttribute("aria-expanded", String(open));
};
$("#clearReports").onclick = () => {
  selectedReports.clear();
  syncReports();
  load();
};
document.addEventListener("click", (e) => {
  if (!e.target.closest("#multiReport")) $("#reportDropdown").hidden = true;
});
$("#newPdf").onclick = () => show("newModal");
$$("[data-close]").forEach((b) => (b.onclick = () => hide(b.dataset.close)));
$$(".modalBackdrop").forEach(
  (el) =>
    (el.onclick = (e) => {
      if (e.target === el) hide(el.id);
    }),
);
$$("[data-tab]").forEach(
  (btn) =>
    (btn.onclick = () => {
      $$("[data-tab]").forEach((t) => t.classList.toggle("active", t === btn));
      $("#existingTab").hidden = btn.dataset.tab !== "existing";
      $("#uploadTab").hidden = btn.dataset.tab !== "upload";
    }),
);
$("#openInspector").onclick = async () => {
  let r = $("#newReportList").value;
  if (!r) {
    toast("Choose a report");
    return;
  }
  let known = reports.find((x) => x.id === r);
  if (known?.parsed) {
    location.href = "/parse_visuals/" + enc(r) + "/";
    return;
  }
  await run("/api/jobs/prepare/" + enc(r), "Prepare " + r.split("_")[3], r);
};
$("#uploadBtn").onclick = async () => {
  const input = $("#uploadInput");
  if (!input.files.length) {
    toast("Select a PDF");
    return;
  }
  let fd = new FormData();
  fd.append("file", input.files[0]);
  try {
    const data = await req("/api/upload", { method: "POST", body: fd });
    await watchJob(
      data.job,
      "Parse · " + data.report.split("_")[3],
      data.report,
    );
  } catch (e) {
    toast(e.message);
  }
};
$("#jobDone").onclick = () => hide("jobModal");
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") $$(".modalBackdrop").forEach((x) => hide(x.id));
});
refresh();
