// Chart and table data as CSV, for the "Download CSV" button under every chart and table
// whose data may be redistributed (src/lib/licence.js). Pure functions: used in the browser by
// src/scripts/charts.js and tested in tests/csv.test.js. The CSV holds exactly the numbers the
// chart is drawn from (the full history it was given, not only the years on screen), one row
// per date or category, one column per line or component.

export function cell(v) {
  if (v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v))) return "";
  const s = String(v);
  return /[",\n\r]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
}

export function toCsv({ header, rows }) {
  return [header, ...rows].map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n";
}

// Wide table from [{label, points: [[key, value], ...]}]: one row per key, sorted.
function wide(keyName, series) {
  const keys = [...new Set(series.flatMap((s) => s.points.map((p) => p[0])))].sort((a, b) =>
    typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b)));
  const maps = series.map((s) => new Map(s.points.map(([k, v]) => [k, v])));
  return { header: [keyName, ...series.map((s) => s.label)], rows: keys.map((k) => [k, ...maps.map((m) => m.get(k) ?? null)]) };
}

// The table behind a chart spec (the JSON in a [data-chart] attribute).
export function specTable(spec) {
  switch (spec.kind) {
    case "stacked": {
      const comps = [...new Set(spec.rows.map((r) => r.component))];
      const series = comps.map((c) => ({ label: c, points: spec.rows.filter((r) => r.component === c).map((r) => [r.period, r.pp]) }));
      if (spec.total) series.push({ label: "Total", points: spec.total });
      return wide("period", series);
    }
    case "hbar": {
      const rows = [...spec.rows].sort((a, b) => b.value - a.value).map((r) => [r.label, r.value]);
      if (spec.reference !== undefined && spec.reference !== null) rows.push([spec.referenceLabel ?? "Reference", spec.reference]);
      return { header: ["name", spec.xLabel ?? "value"], rows };
    }
    case "curve":
      return wide("years_to_maturity", spec.curves);
    case "fan": {
      const header = ["period", "outturn", "projection", "low_50", "high_50", "low_70", "high_70", "low_90", "high_90"];
      const rows = spec.history.map(([d, v]) => [d, v, null, null, null, null, null, null, null]);
      for (const p of spec.path) {
        if (p.anchor) continue;
        rows.push([p.date, null, p.mid, p.lo50, p.hi50, p.lo70, p.hi70, p.lo90, p.hi90]);
      }
      return { header, rows };
    }
    case "scatter":
      return { header: ["period", spec.xLabel ?? "x", spec.yLabel ?? "y"], rows: spec.points.map(([x, y, , period]) => [period, x, y]) };
    default:     // line charts ("lines" and the default series charts)
      return wide("period", spec.series.map((s) => ({ label: s.label, points: s.points })));
  }
}

// "CPI inflation, y/y (%)" -> "cpi-inflation-y-y"
export function fileName(title) {
  const slug = String(title ?? "data").toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 80);
  return `${slug || "data"}.csv`;
}
