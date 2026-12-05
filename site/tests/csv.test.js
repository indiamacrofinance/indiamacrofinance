import assert from "node:assert/strict";
import test from "node:test";
import { cell, fileName, specTable, toCsv } from "../src/lib/csv.js";

test("cells are quoted only when needed; missing values are empty", () => {
  assert.equal(cell("Food, beverages"), '"Food, beverages"');
  assert.equal(cell('a "b"'), '"a ""b"""');
  assert.equal(cell(null), "");
  assert.equal(cell(NaN), "");
  assert.equal(cell(-0.25), "-0.25");
});

test("line charts become one row per period, one column per line, full history", () => {
  const spec = { years: 1, series: [
    { label: "Headline", points: [["2026-08-01", 5.1], ["2026-09-01", 5.4]] },
    { label: "Core", points: [["2026-09-01", 4.0]] }] };
  const t = specTable(spec);
  assert.deepEqual(t.header, ["period", "Headline", "Core"]);
  assert.deepEqual(t.rows, [["2026-08-01", 5.1, null], ["2026-09-01", 5.4, 4.0]]);
  assert.equal(toCsv(t), "period,Headline,Core\r\n2026-08-01,5.1,\r\n2026-09-01,5.4,4\r\n");
});

test("stacked bars keep each component and the total", () => {
  const t = specTable({ kind: "stacked", rows: [
    { period: "2026-09-01", component: "Food", pp: 2 }, { period: "2026-09-01", component: "Core", pp: 1.5 }],
    total: [["2026-09-01", 3.5]] });
  assert.deepEqual(t.header, ["period", "Food", "Core", "Total"]);
  assert.deepEqual(t.rows, [["2026-09-01", 2, 1.5, 3.5]]);
});

test("ranked bars sort and append the reference line", () => {
  const t = specTable({ kind: "hbar", rows: [{ label: "Goa", value: 2 }, { label: "Bihar", value: 6 }], reference: 4, referenceLabel: "All India" });
  assert.deepEqual(t.rows, [["Bihar", 6], ["Goa", 2], ["All India", 4]]);
});

test("fan charts list outturns then the projection path with its ranges", () => {
  const t = specTable({ kind: "fan", history: [["2026-07-01", 5]], path: [
    { date: "2026-07-01", anchor: true, mid: 5 },
    { date: "2026-10-01", mid: 4.6, lo50: 4.2, hi50: 5, lo70: 4, hi70: 5.2, lo90: 3.6, hi90: 5.6 }] });
  assert.equal(t.rows.length, 2);
  assert.deepEqual(t.rows[1], ["2026-10-01", null, 4.6, 4.2, 5, 4, 5.2, 3.6, 5.6]);
});

test("file names are readable slugs", () => {
  assert.equal(fileName("CPI inflation by state, Oct 2026"), "cpi-inflation-by-state-oct-2026.csv");
  assert.equal(fileName(""), "data.csv");
});
