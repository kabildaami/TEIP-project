/* Adds independent JSON-backed CSV extraction to saved selections inside the legacy Inspector. */
(() => {
  "use strict";
  const anchor = document.querySelector("#teip-extract-tools");
  if (!anchor) return;
  const report = decodeURIComponent(anchor.dataset.report);
  const short = (s) => encodeURIComponent(s);
  let objects = [],
    busy = new Set(),
    timer = null;
  const status = (message, alert = false) => {
    let node = document.getElementById("teip-visual-csv-toast");
    if (!node) {
      node = document.createElement("div");
      node.id = "teip-visual-csv-toast";
      document.body.appendChild(node);
    }
    node.textContent = message;
    node.dataset.error = String(alert);
    node.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => (node.hidden = true), 4200);
  };
  async function fetchObjects() {
    try {
      const res = await fetch(
        "/parse_visuals/" + short(report) + "/api/objects",
      );
      if (res.ok) {
        const result = await res.json();
        objects = Array.isArray(result) ? result : [];
        addButtons();
      }
    } catch (e) {}
  }
  function fileFor(item) {
    return String(item.image || "")
      .replaceAll("\\", "/")
      .split("/")
      .pop();
  }
  function addButtons() {
    document.querySelectorAll("#pageEntries .savedfiles").forEach((el) => {
      if (el.querySelector(".teip-single-csv")) return;
      const title = el.querySelector("b")?.textContent?.trim();
      const source = objects.find((o) => o.title === title && fileFor(o));
      if (!source) return;
      const btn = document.createElement("button");
      btn.className = "teip-single-csv";
      btn.type = "button";
      btn.textContent = "Extract CSV ↗";
      btn.addEventListener("click", () => extract(source, btn));
      // Remove legacy native-extraction CSV download: only JSON-backed export is used here.
      el.querySelectorAll('a[href$="/csv"]').forEach((a) => a.remove());
      el.appendChild(btn);
    });
    // Add export button to the sidebar entries after clicking them by matching their title and page.
    document.querySelectorAll("#entries .entry").forEach((el) => {
      if (el.querySelector(".teip-single-csv")) return;
      const title = (el.querySelector("strong")?.textContent || "")
        .replace(/^[▦▥]\s*/, "")
        .trim();
      const page = Number(el.dataset.page);
      const source = objects.find(
        (o) => o.title === title && Number(o.page) === page && fileFor(o),
      );
      if (!source) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "teip-single-csv";
      btn.textContent = "Extract CSV";
      btn.onclick = (e) => {
        e.stopPropagation();
        extract(source, btn);
      };
      el.appendChild(btn);
    });
  }
  async function extract(item, button) {
    const name = fileFor(item),
      kind = item.kind;
    if (!name || !["table", "figure"].includes(kind))
      return status("Save this visual before extracting CSV.", true);
    if (busy.has(item.id)) return;
    busy.add(item.id);
    button.disabled = true;
    button.textContent = "Analyzing…";
    try {
      const resp = await fetch(
        `/api/jobs/extract-one/${short(report)}/${kind}/${short(name)}`,
        { method: "POST" },
      );
      const job = await resp.json();
      if (!resp.ok) throw Error(job.detail || "Unable to start extraction");
      for (let attempts = 0; attempts < 900; attempts++) {
        await new Promise((r) => setTimeout(r, 1100));
        const res = await fetch("/api/jobs/" + short(job.id));
        const state = await res.json();
        if (state.status === "success") {
          button.textContent = "Extract CSV ↗";
          status("CSV ready: " + (item.title || name));
          const a = document.createElement("a");
          a.href =
            state.download_url ||
            `/api/csv/${short(report)}/${kind}/${short(name)}`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          return;
        }
        if (state.status === "error" || state.status === "canceled")
          throw Error(state.message || "Extraction failed");
        button.textContent = `Extracting ${Math.round(state.percentage || 0)}%`;
      }
      throw Error("Job is still running. Check the server logs.");
    } catch (e) {
      status(e.message, true);
    } finally {
      busy.delete(item.id);
      button.disabled = false;
      button.textContent = "Extract CSV ↗";
    }
  }
  const root = document.querySelector("#entries");
  const page = document.querySelector("#pageEntries");
  for (const target of [root, page])
    if (target)
      new MutationObserver(addButtons).observe(target, {
        childList: true,
        subtree: false,
      });
  fetchObjects();
  setInterval(fetchObjects, 5000);
})();
