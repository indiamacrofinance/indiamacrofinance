// "Download CSV" buttons. A chart opts in with data-download on its [data-chart] element; a
// table with a data-csv attribute holding {name, header, rows} (raw values, not the formatted
// text). Components set these only when the data may be redistributed (src/lib/licence.js).
import { fileName, specTable, toCsv } from "../lib/csv.js";

function save(name, table) {
  const blob = new Blob(["﻿" + toCsv(table)], { type: "text/csv;charset=utf-8" });   // BOM: Excel reads ₹ right
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: fileName(name) });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function button(onClick, label = "Download CSV") {
  const b = Object.assign(document.createElement("button"), { type: "button", className: "dl-csv", textContent: label });
  b.addEventListener("click", onClick);
  return b;
}

export function addDownloads(root = document) {
  for (const el of root.querySelectorAll("[data-chart][data-download]:not([data-dl-ready])")) {
    el.dataset.dlReady = "1";
    const fig = el.closest("figure");
    const title = el.dataset.download || fig?.querySelector(".chart-title")?.textContent;
    let cap = fig?.querySelector("figcaption");
    if (!cap) cap = (fig ?? el.parentElement).appendChild(document.createElement("figcaption"));
    cap.prepend(button(() => save(title, specTable(JSON.parse(el.dataset.chart))), "Download chart data (CSV)"));
  }
  for (const el of root.querySelectorAll("[data-csv]:not([data-dl-ready])")) {
    el.dataset.dlReady = "1";
    const spec = JSON.parse(el.dataset.csv);
    const wrap = Object.assign(document.createElement("p"), { className: "dl-row" });
    wrap.append(button(() => save(spec.name, spec), "Download table (CSV)"));
    el.after(wrap);
  }
}

addDownloads();
