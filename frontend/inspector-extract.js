(() => {
  "use strict";
  const root = document.querySelector("#teip-extract-tools");
  if (!root) return;
  const report = decodeURIComponent(root.dataset.report);
  const $ = (id) => document.getElementById(id);
  let timer = null,
    started = false;
  const safe = (s) =>
    String(s ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  function duration(sec) {
    if (sec == null) return "Estimating time…";
    sec = Math.max(0, Math.round(sec));
    const m = Math.floor(sec / 60),
      s = sec % 60;
    return m ? `≈ ${m}m ${s}s remaining` : `≈ ${s}s remaining`;
  }
  function display(j) {
    const pct = Math.min(100, Math.max(0, Number(j.percentage) || 0));
    $("teip-meter-fill").style.width = pct + "%";
    $("teip-percent").textContent = pct.toFixed(pct % 1 ? 1 : 0) + "%";
    $("teip-eta").textContent =
      j.status === "success"
        ? "Completed"
        : j.status === "error"
          ? "Stopped"
          : duration(j.eta_seconds);
    const cur = j.current_visual;
    const item = cur
      ? `${cur.kind === "table" ? "Table" : "Figure"} ${cur.index}/${cur.count} · ${cur.title}`
      : j.phase === "csv"
        ? "Building integrated CSV database…"
        : "";
    $("teip-current").textContent =
      item || j.message || "Preparing extraction…";
    $("teip-phase").textContent = j.message || j.status;
    $("teip-count").textContent =
      `${j.completed || 0} / ${j.total || 0} steps completed`;
    $("teip-events").innerHTML = (j.events || [])
      .slice(-14)
      .reverse()
      .map(
        (e) =>
          `<div class="teip-event"><i></i><span>${safe(e.text)}</span></div>`,
      )
      .join("");
    $("teip-extract-panel").dataset.status = j.status;
    if (j.status === "success" || j.status === "error") {
      clearInterval(timer);
      timer = null;
      started = false;
      $("teip-extract-all").disabled = false;
    }
  }
  async function check(id) {
    try {
      let resp = await fetch("/api/jobs/" + encodeURIComponent(id));
      if (!resp.ok) throw Error("Unable to load job status");
      display(await resp.json());
    } catch (e) {
      $("teip-phase").textContent = e.message;
    }
  }
  $("teip-extract-all").addEventListener("click", async () => {
    if (started) return;
    started = true;
    $("teip-extract-all").disabled = true;
    $("teip-extract-panel").hidden = false;
    $("teip-phase").textContent = "Starting extraction…";
    $("teip-events").innerHTML = "";
    $("teip-meter-fill").style.width = "0%";
    try {
      let response = await fetch(
        "/api/jobs/extract-all/" + encodeURIComponent(report),
        { method: "POST" },
      );
      let j = await response.json();
      if (!response.ok) throw Error(j.detail || "Could not start extraction");
      display(j);
      if (timer) clearInterval(timer);
      timer = setInterval(() => check(j.id), 1200);
      await check(j.id);
    } catch (e) {
      $("teip-phase").textContent = e.message;
      started = false;
      $("teip-extract-all").disabled = false;
      $("teip-extract-panel").dataset.status = "error";
    }
  });
  $("teip-panel-close").addEventListener("click", () => {
    $("teip-extract-panel").hidden = true;
  });
})();
