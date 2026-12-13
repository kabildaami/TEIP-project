const apiBase = location.pathname.replace(/\/$/, "") + "/api";

const $ = (id) => document.getElementById(id);
let report = null,
  page = 1,
  mode = "browse",
  box = null,
  rotation = 0,
  dragStart = null,
  objects = [],
  filter = "all",
  modalItem = null,
  modalBusy = false;
const request = async (path, opts) => {
  const res = await fetch(path, opts);
  let body = await res.json();
  if (!res.ok) throw Error(body.detail || res.statusText);
  return body;
};
const val = (v) => Math.min(1, Math.max(0, v));
function selectMode(next) {
  if (typeof stopAutoScroll === "function") stopAutoScroll();
  dragStart = null;
  dragPointerId = null;
  mode = next;
  box = null;
  rotation = 0;
  $("selection").hidden = true;
  $("selectionControls").hidden = true;
  $("status").innerHTML = "";
  $("overlay").classList.toggle("inactive", next === "browse");
  $("modeLabel").textContent =
    next === "browse"
      ? "Browse mode"
      : next === "table"
        ? "Table selection"
        : "Figure selection";
  $("instructions").textContent =
    next === "browse"
      ? "Choose Table or Figure, then drag over the page."
      : "Draw a rectangle around the entire " +
        next +
        ", excluding unrelated paragraphs. Then rotate if needed and click Parse & save.";
  $("modeHelp").textContent =
    next === "browse"
      ? "Browse or choose a selection tool"
      : "Click and drag to select " + next;
  for (const [id, m] of [
    ["browseBtn", "browse"],
    ["tableBtn", "table"],
    ["figureBtn", "figure"],
  ])
    $(id).classList.toggle("active", m === next);
  $("extractionHint").textContent =
    next === "table"
      ? "Native cells will be exported when detected; OCR fallback requires CSV review."
      : "Chart crop saved as PNG. Chart data extraction is not enabled.";
}
async function loadPage(n) {
  if (!report || n < 1 || n > report.page_count) return;
  page = n;
  selectMode("browse");
  $("pageCount").textContent = `Page ${page} / ${report.page_count}`;
  $("prevBtn").disabled = page === 1;
  $("nextBtn").disabled = page === report.page_count;
  $("pageImage").src = `${apiBase}/page/${page}?v=${Date.now()}`;
  $("pageText").hidden = true;
  $("toggleText").textContent = "Show page text";
  renderObjects();
}
function point(ev) {
  let r = $("overlay").getBoundingClientRect();
  return {
    x: val((ev.clientX - r.left) / r.width),
    y: val((ev.clientY - r.top) / r.height),
  };
}
function draw() {
  if (!box) return;
  let r = $("selection");
  r.hidden = false;
  r.style.left = box.x0 * 100 + "%";
  r.style.top = box.y0 * 100 + "%";
  r.style.width = (box.x1 - box.x0) * 100 + "%";
  r.style.height = (box.y1 - box.y0) * 100 + "%";
}
// Smooth edge auto-scroll while drawing a crop. Pointer capture keeps the drag active
// even when the pointer leaves the visible portion of the page.
const viewer = $("viewer"),
  overlay = $("overlay");
let dragPointerId = null,
  dragClient = null,
  scrollFrame = null;
const EDGE_ZONE = 72,
  MAX_SCROLL_PX_PER_SECOND = 780;
function updateDragBox(clientX, clientY) {
  if (!dragStart) return;
  const p = point({ clientX, clientY });
  box = {
    x0: Math.min(dragStart.x, p.x),
    y0: Math.min(dragStart.y, p.y),
    x1: Math.max(dragStart.x, p.x),
    y1: Math.max(dragStart.y, p.y),
  };
  draw();
}
function edgeVelocity(position, min, max) {
  const near = Math.min(EDGE_ZONE, Math.max(1, (max - min) / 3));
  if (position < min + near) {
    const strength = Math.min(1, (min + near - position) / near);
    return -MAX_SCROLL_PX_PER_SECOND * strength * strength;
  }
  if (position > max - near) {
    const strength = Math.min(1, (position - (max - near)) / near);
    return MAX_SCROLL_PX_PER_SECOND * strength * strength;
  }
  return 0;
}
let lastScrollTimestamp = null;
function autoScrollTick(timestamp) {
  if (!dragStart || !dragClient) {
    scrollFrame = null;
    lastScrollTimestamp = null;
    return;
  }
  const dt =
    lastScrollTimestamp === null
      ? 0
      : Math.min(0.05, (timestamp - lastScrollTimestamp) / 1000);
  lastScrollTimestamp = timestamp;
  const r = viewer.getBoundingClientRect();
  // Scroll the report viewer only, never the left/right sidebars.
  // Edge intensity increases smoothly as the pointer approaches a boundary.
  const vx = edgeVelocity(dragClient.x, r.left, r.right);
  const vy = edgeVelocity(dragClient.y, r.top, r.bottom);
  if (vx || vy) {
    viewer.scrollLeft += vx * dt;
    viewer.scrollTop += vy * dt;
    // The page moved underneath the captured pointer: recompute the crop.
    updateDragBox(dragClient.x, dragClient.y);
  }
  scrollFrame = requestAnimationFrame(autoScrollTick);
}
function stopAutoScroll() {
  if (scrollFrame !== null) cancelAnimationFrame(scrollFrame);
  scrollFrame = null;
  lastScrollTimestamp = null;
  dragClient = null;
}
overlay.addEventListener("pointerdown", (ev) => {
  if (mode === "browse" || ev.button !== 0) return;
  ev.preventDefault();
  dragStart = point(ev);
  dragPointerId = ev.pointerId;
  dragClient = { x: ev.clientX, y: ev.clientY };
  box = null;
  overlay.setPointerCapture(ev.pointerId);
  stopAutoScroll(); // clear any loop left from a previous drag
  dragClient = { x: ev.clientX, y: ev.clientY };
  scrollFrame = requestAnimationFrame(autoScrollTick);
});
overlay.addEventListener("pointermove", (ev) => {
  if (!dragStart || ev.pointerId !== dragPointerId) return;
  dragClient = { x: ev.clientX, y: ev.clientY };
  updateDragBox(ev.clientX, ev.clientY);
});
async function completeSelection(ev) {
  if (!dragStart || ev.pointerId !== dragPointerId) return;
  updateDragBox(ev.clientX, ev.clientY);
  dragStart = null;
  dragPointerId = null;
  stopAutoScroll();
  if (overlay.hasPointerCapture(ev.pointerId))
    overlay.releasePointerCapture(ev.pointerId);
  if (!box || box.x1 - box.x0 < 0.008 || box.y1 - box.y0 < 0.008) {
    $("selection").hidden = true;
    return;
  }
  rotation = 0;
  $("selectionControls").hidden = false;
  $("status").innerHTML = "";
  $("titleInput").value = "";
  updatePreview();
  try {
    const q = new URLSearchParams(box);
    const r = await request(`${apiBase}/selection-title/${page}?${q}`);
    $("titleInput").value = r.title || "";
  } catch (e) {
    showStatus(e.message, true);
  }
}
overlay.addEventListener("pointerup", completeSelection);
overlay.addEventListener("pointercancel", (ev) => {
  if (ev.pointerId !== dragPointerId) return;
  dragStart = null;
  dragPointerId = null;
  stopAutoScroll();
  box = null;
  $("selection").hidden = true;
});
// Prevent the browser from selecting text or performing its own native image drag.
viewer.addEventListener("dragstart", (ev) => ev.preventDefault());
function updatePreview() {
  if (!box || !$("pageImage").naturalWidth) return;
  let img = $("pageImage"),
    cv = $("cropPreview"),
    sx = Math.floor(box.x0 * img.naturalWidth),
    sy = Math.floor(box.y0 * img.naturalHeight),
    w = Math.max(1, Math.ceil((box.x1 - box.x0) * img.naturalWidth)),
    h = Math.max(1, Math.ceil((box.y1 - box.y0) * img.naturalHeight));
  let rotated = rotation % 180 !== 0;
  cv.width = rotated ? h : w;
  cv.height = rotated ? w : h;
  let ctx = cv.getContext("2d");
  ctx.translate(cv.width / 2, cv.height / 2);
  ctx.rotate((rotation * Math.PI) / 180);
  ctx.drawImage(img, sx, sy, w, h, -w / 2, -h / 2, w, h);
  $("angleLabel").textContent = "Rotation " + rotation + "°";
}
function rotate(degrees) {
  rotation = (rotation + degrees + 360) % 360;
  updatePreview();
}
function showStatus(message, error = false) {
  $("status").innerHTML = `<div class="notice ${error ? "error" : ""}"></div>`;
  $("status").firstChild.textContent = message;
}
$("parseBtn").onclick = async () => {
  if (!box || mode === "browse") return;
  let btn = $("parseBtn");
  btn.disabled = true;
  btn.textContent = "Processing selection…";
  try {
    let r = await request(apiBase + "/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        kind: mode,
        page,
        box,
        rotation,
        title: $("titleInput").value,
      }),
    });
    showStatus(
      `${r.kind === "table" ? "Table" : "Figure"} saved: ${r.title}. ${r.kind === "table" ? "Method: " + r.extraction_method + ". Verify the CSV." : ""}`,
    );
    await refreshObjects();
    $("selectionControls").hidden = true;
    box = null;
    $("selection").hidden = true;
  } catch (e) {
    showStatus(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Parse & save";
  }
};
const escapeHtml = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
function renderObjects() {
  if (!report) return;
  let current = objects.filter((o) => o.page === page);
  $("allCount").textContent = objects.length;
  $("tableCount").textContent = objects.filter(
    (o) => o.kind === "table",
  ).length;
  $("figureCount").textContent = objects.filter(
    (o) => o.kind === "figure",
  ).length;
  let filtered = objects.filter((o) => filter === "all" || o.kind === filter);
  $("entries").innerHTML = filtered.length
    ? filtered
        .map(
          (o) =>
            `<div class="entry" data-item="${o.id}" role="button" tabindex="0"><strong>${o.kind === "table" ? "▦" : "▥"} ${escapeHtml(o.title)}</strong><small>Page ${o.page} · ${o.kind} · ${o.rotation}°</small></div>`,
        )
        .join("")
    : '<div class="muted">No saved selections.</div>';
  $("entries")
    .querySelectorAll("[data-item]")
    .forEach((el) => {
      el.onclick = () => openSavedModal(el.dataset.item);
      el.onkeydown = (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openSavedModal(el.dataset.item);
        }
      };
    });
  $("pageEntries").innerHTML = current.length
    ? current
        .map(
          (o) =>
            `<div class="savedfiles"><b>${escapeHtml(o.title)}</b><div><a href="#" data-open="${o.id}">Preview / rename / delete</a></div><a href="${apiBase}/artifact/${encodeURIComponent(o.id)}/image" download>Download PNG ↓</a>${o.csv ? `<a href="${apiBase}/artifact/${encodeURIComponent(o.id)}/csv" download>Download CSV ↓</a>` : ""}</div>`,
        )
        .join("")
    : "No selections saved on this page.";
  $("pageEntries")
    .querySelectorAll("[data-open]")
    .forEach(
      (el) =>
        (el.onclick = (e) => {
          e.preventDefault();
          openSavedModal(el.dataset.open);
        }),
    );
}
function openSavedModal(id) {
  let item = objects.find((o) => o.id === id);
  if (!item) return;
  modalItem = id;
  $("modalHeading").textContent =
    item.kind === "figure" ? "Figure preview" : "Table preview";
  $("modalSubheading").textContent =
    `Page ${item.page} · ${item.kind} · ${item.rotation}°`;
  $("modalTitle").value = item.title;
  $("modalStatus").textContent = "";
  $("modalImage").src = `${apiBase}/artifact/${encodeURIComponent(id)}/image`;
  $("modalDownloadImage").href =
    `${apiBase}/artifact/${encodeURIComponent(id)}/image`;
  $("modalDownloadCSV").hidden = !item.csv;
  if (item.csv)
    $("modalDownloadCSV").href =
      `${apiBase}/artifact/${encodeURIComponent(id)}/csv`;
  $("savedModal").classList.add("open");
  $("savedModal").setAttribute("aria-hidden", "false");
  $("modalClose").focus();
}
function closeSavedModal() {
  if (modalBusy) return;
  $("savedModal").classList.remove("open");
  $("savedModal").setAttribute("aria-hidden", "true");
  modalItem = null;
  $("modalImage").removeAttribute("src");
}
$("modalClose").onclick = closeSavedModal;
$("savedModal").addEventListener("click", (ev) => {
  if (ev.target === $("savedModal")) closeSavedModal();
});
$("modalRename").onclick = async () => {
  if (!modalItem || modalBusy) return;
  let title = $("modalTitle").value.trim();
  if (!title) {
    $("modalStatus").textContent = "Enter a title first.";
    return;
  }
  modalBusy = true;
  $("modalRename").disabled = true;
  try {
    await request(`${apiBase}/objects/${encodeURIComponent(modalItem)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    await refreshObjects();
    closeSavedModalForce();
  } catch (e) {
    $("modalStatus").textContent = e.message;
  } finally {
    modalBusy = false;
    $("modalRename").disabled = false;
  }
};
function closeSavedModalForce() {
  modalBusy = false;
  closeSavedModal();
}
$("modalDelete").onclick = async () => {
  if (!modalItem || modalBusy) return;
  let item = objects.find((o) => o.id === modalItem);
  if (
    !confirm(
      `Delete ${item?.kind || "selection"} "${item?.title || ""}" and its saved files? This cannot be undone.`,
    )
  )
    return;
  modalBusy = true;
  $("modalDelete").disabled = true;
  try {
    await request(`${apiBase}/objects/${encodeURIComponent(modalItem)}`, {
      method: "DELETE",
    });
    await refreshObjects();
    closeSavedModalForce();
  } catch (e) {
    $("modalStatus").textContent = e.message;
  } finally {
    modalBusy = false;
    $("modalDelete").disabled = false;
  }
};
async function refreshObjects() {
  objects = await request(apiBase + "/objects");
  renderObjects();
}
for (const [id, m] of [
  ["browseBtn", "browse"],
  ["tableBtn", "table"],
  ["figureBtn", "figure"],
])
  $(id).onclick = () => selectMode(m);
$("rotateLeft").onclick = () => rotate(270);
$("rotateRight").onclick = () => rotate(90);
$("prevBtn").onclick = () => loadPage(page - 1);
$("nextBtn").onclick = () => loadPage(page + 1);
for (const [id, f] of [
  ["allTab", "all"],
  ["tablesTab", "table"],
  ["figuresTab", "figure"],
])
  $(id).onclick = () => {
    filter = f;
    for (const id2 of ["allTab", "tablesTab", "figuresTab"])
      $(id2).classList.toggle("active", id2 === id);
    renderObjects();
  };
$("toggleText").onclick = async () => {
  if (!$("pageText").hidden) {
    $("pageText").hidden = true;
    $("toggleText").textContent = "Show page text";
    return;
  }
  let r = await request(apiBase + "/text/" + page);
  $("pageText").textContent = r.markdown;
  $("pageText").hidden = false;
  $("toggleText").textContent = "Hide page text";
};
$("textBtn").onclick = () => $("toggleText").click();
window.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && modalItem) {
    closeSavedModal();
    return;
  }
  if (
    modalItem ||
    ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)
  )
    return;
  if (ev.key === "ArrowLeft") loadPage(page - 1);
  if (ev.key === "ArrowRight") loadPage(page + 1);
  if (ev.key === "Escape") {
    if (modalItem) {
      closeSavedModal();
      return;
    }
    selectMode("browse");
  }
});
(async () => {
  try {
    report = await request(apiBase + "/info");
    $("reportName").textContent = report.report;
    $("reportSubtitle").textContent =
      `${report.page_count} pages · Select, rotate, extract`;
    await refreshObjects();
    loadPage(1);
  } catch (e) {
    $("reportName").textContent = "Failed to load report";
    showStatus(e.message, true);
  }
})();
