import assert from "node:assert/strict";
import { test } from "node:test";
import type { CompletenessRow, DailyRow, DataQualityRow, HourlyRow, MissingRow, MonthlyRow, TouRow } from "../api/types.ts";
import {
  bucketLabel, COMPLETENESS_COLUMNS, csvFilename, csvSafe, DAILY_COLUMNS, exportEntity, exportLimitNote, exportQuery, forHourWindow, HOURLY_COLUMNS, PERIOD_COLUMNS, maxDaysFor, MISSING_COLUMNS, MONTHLY_COLUMNS, QUALITY_COLUMNS, reportQuery,
  rowsHaveHourWindow, rowsToCsv, toCsv, touColumns, touQuery,
} from "./reports.ts";
import { buildQuery } from "./query.ts";

test("CSV quoting follows RFC 4180", () => {
  assert.equal(toCsv(["a", "b"], [["x", "y"]]), "a,b\r\nx,y\r\n");
  assert.equal(toCsv(["a"], [["has,comma"], ['say "hi"'], ["line\nbreak"], [null], [undefined], [0]]), 'a\r\n"has,comma"\r\n"say ""hi"""\r\n"line\nbreak"\r\n\r\n\r\n0\r\n');
});

test("formulas are neutralised, plain numbers are not", () => {
  for (const evil of ["=SUM(A1:A9)", "+1+1", "-cmd|' /C calc'!A0", "@SUM(1)", "\tTAB", "\rCR"]) assert.equal(csvSafe(evil), `'${evil}`, evil);
  for (const fine of ["12.500", "-3", "0", 5, 0.25]) assert.equal(csvSafe(fine), String(fine));
  assert.equal(csvSafe("PBS-1"), "PBS-1");
  assert.equal(csvSafe("a=b"), "a=b");                       // only a LEADING formula character matters
  assert.equal(csvSafe("--1"), "'--1");                      // looks numeric-ish but is not a plain number
});

test("filenames are safe and descriptive", () => {
  assert.equal(csvFilename("PBS daily", "2026-01-01", "2026-01-31"), "report-pbs-daily-2026-01-01_2026-01-31.csv");
  assert.equal(csvFilename("../../etc", "a", "b"), "report-etc-a_b.csv");
});

test("limits come from the backend contract", () => {
  assert.equal(maxDaysFor("HOURLY"), 31);
  assert.equal(maxDaysFor("DAILY"), 366);
  assert.equal(maxDaysFor("SUMMARY"), 366);
  assert.equal(maxDaysFor("MONTHLY"), 731);
  assert.equal(maxDaysFor("TOU"), 366);
});

test("query building: no statuses means 'use the server default'", () => {
  const q = buildQuery(reportQuery({ from: "2026-01-01", to: "2026-01-31", statuses: [], grain: "DAILY" }));
  assert.equal(q, "?date_from=2026-01-01&date_to=2026-01-31&grain=DAILY");
  const q2 = buildQuery(reportQuery({ from: "2026-01-01", to: "2026-01-02", statuses: ["APPROVED", "DRAFT"], groupBy: "zone", pbsId: 7 }));
  assert.equal(q2, "?date_from=2026-01-01&date_to=2026-01-02&status=APPROVED&status=DRAFT&group_by=zone&pbs_id=7");
});

const ent = { entity_id: 1, entity_code: "PA", entity_name: "PBS A" };
const hourly: HourlyRow = { ...ent, entry_date: "2026-01-10", entry_hour: 5, hour_start_at: "2026-01-09T23:00:00Z", partial_feeder_hours: 0, received_from_grid_mw: "10.000", local_generation_mw: null, loadshed_mw: "0.000", loss_mw: null, entered_demand_mw: null, feeders_reporting: 2, entries_count: 2, official_demand_mw: null, official_demand_incomplete_entries: 1 };
const daily: DailyRow = { ...ent, entry_date: "2026-01-10", hours_reporting: 24, entries_count: 48, received_from_grid_avg_mw: "10.500", received_from_grid_peak_mw: "12.000", local_generation_avg_mw: null, local_generation_peak_mw: null, loadshed_avg_mw: "0.000", loadshed_peak_mw: "0.000", loss_avg_mw: null, loss_peak_mw: null, entered_demand_avg_mw: null, entered_demand_peak_mw: null, official_demand_avg_mw: "200.000", peak_demand_mw: "215.000", peak_demand_hour: 19, demand_hours_complete: 23, demand_hours_incomplete: 1 };
const measures = { received_from_grid_avg_mw: "10.000", received_from_grid_max_mw: "12.000", local_generation_avg_mw: null, local_generation_max_mw: null, loadshed_avg_mw: null, loadshed_max_mw: null, loss_avg_mw: null, loss_max_mw: null, entered_demand_avg_mw: null, entered_demand_max_mw: null, official_demand_avg_mw: null, peak_demand_mw: "215.000", peak_demand_date: "2026-01-11", peak_demand_hour: 19, demand_hours_complete: 1, demand_hours_incomplete: 0 };
const monthly: MonthlyRow = { ...ent, ...measures, month: "2026-01-01", days_reporting: 2, hours_reporting: 3, entries_count: 4 };
const touRow: TouRow = { ...ent, ...measures, period_date: "2026-01-01", hour_of_day: null, day_type: "HOLIDAY", bucket: "SUPER_OFF_PEAK", hours_count: 1, entries_count: 2, holiday_fallback_hours: 1 };
const comp: CompletenessRow = { ...ent, expected_periods: 48, present_periods: 24, any_status_periods: 29, completeness_pct: "50.00" };
const miss: MissingRow = { entry_date: "2026-01-10", pbs_id: 1, pbs_code: "PA", grid_id: 1, grid_code: "G1", feeder_id: 1, feeder_code: "F1", period_minutes: 60, periods_expected: 24, periods_present: 22, periods_missing: 2, missing_periods: [7, 8], missing_periods_compact: "06:00-08:00", periods_in_other_statuses: 1 };
const quality: DataQualityRow = { ...ent, expected_periods: 24, present_periods: 20, completeness_pct: null, total_entries: 30, eligible_entries: 20, status_counts: { DRAFT: 10, APPROVED: 20 }, eligible_null_counts: { local: 3 }, revised_entries: 2 };

/** Minimal RFC 4180 line splitter (quotes, doubled quotes) so the test does not trip over commas inside quoted headers. */
function splitCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (quoted) {
      if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++; }
      else if (ch === '"') quoted = false;
      else cur += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") { out.push(cur); cur = ""; }
    else cur += ch;
  }
  out.push(cur);
  return out;
}

test("the CSV splitter used by these tests understands quoted commas", () => {
  assert.deepEqual(splitCsvLine('a,"b,c","say ""hi""",'), ["a", "b,c", 'say "hi"', ""]);
});

test("table and CSV share the same columns: header count equals cell count for every report", () => {
  const cases: [readonly { header: string; value: (r: never) => unknown }[], unknown][] = [
    [HOURLY_COLUMNS as never, hourly], [DAILY_COLUMNS as never, daily], [MONTHLY_COLUMNS as never, monthly],
    ...(["SUMMARY", "DAILY", "MONTHLY", "HOUR_OF_DAY"] as const).map((g) => [touColumns(g) as never, touRow] as [never, unknown]), [COMPLETENESS_COLUMNS as never, comp], [MISSING_COLUMNS as never, miss], [QUALITY_COLUMNS as never, quality],
  ];
  for (const [cols, row] of cases) {
    const csv = rowsToCsv(cols as never, [row] as never).trimEnd().split("\r\n");
    assert.equal(csv.length, 2);
    assert.equal(splitCsvLine(csv[0] ?? "").length, cols.length);
    assert.equal(splitCsvLine(csv[1] ?? "").length, cols.length);
    assert.deepEqual(splitCsvLine(csv[0] ?? ""), cols.map((c) => c.header));
  }
});

test("missing values export as empty cells, never as zero", () => {
  const line = rowsToCsv(HOURLY_COLUMNS, [hourly]).split("\r\n")[1] ?? "";
  assert.equal(line, "PA,PBS A,2026-01-10,05:00,10.000,,0.000,,,,2,2,1,0");
  assert.match(rowsToCsv(QUALITY_COLUMNS, [quality]).split("\r\n")[1] ?? "", /^PA,PBS A,24,20,,30,20,10,0,20,0,0,0,3,0,0,0,2$/);   // null completeness stays empty
});

test("hostile text from the server cannot become a formula in the export", () => {
  const evil: HourlyRow = { ...hourly, entity_code: "=HYPERLINK(\"http://x\")", entity_name: "+cmd" };
  const line = rowsToCsv(HOURLY_COLUMNS, [evil]).split("\r\n")[1] ?? "";
  assert.ok(line.startsWith(`"'=HYPERLINK(""http://x"")",'+cmd,`));
});

test("the export endpoint gets singular entity names for every screen entity", async () => {
  const { exportEntity } = await import("./reports.ts");
  assert.equal(exportEntity("pbs"), "pbs");
  assert.equal(exportEntity("grids"), "grid");
  assert.equal(exportEntity("zones"), "zone");
});

test("U-13: only the official-formula maximum is called peak demand; per-measure maxima are 'max'", () => {
  for (const cols of [DAILY_COLUMNS, MONTHLY_COLUMNS, touColumns("SUMMARY")] as readonly { header: string }[][]) {
    const peak = cols.map((c) => c.header).filter((h) => /peak/i.test(h));
    assert.ok(peak.includes("Peak demand (MW, official)"), peak.join("|"));
    assert.deepEqual(peak.filter((h) => !/^Peak (demand \(MW, official\)|date|hour)$/.test(h)), [], "no other column may say peak");
  }
  assert.ok(HOURLY_COLUMNS.some((c) => c.header === "Official demand (MW)"));
});

test("monthly rows show the month and the peak's date and hour", () => {
  const [head, line] = rowsToCsv(MONTHLY_COLUMNS, [monthly]).split("\r\n");
  const values = splitCsvLine(line ?? "");
  const cells = Object.fromEntries(splitCsvLine(head ?? "").map((h, i) => [h, values[i]]));
  assert.equal(cells["Month"], "2026-01");
  assert.equal(cells["Peak date"], "2026-01-11");
  assert.equal(cells["Peak hour"], "19:00");
});

test("TOU columns depend on the grain and labels are plain", () => {
  assert.ok(!touColumns("SUMMARY").some((c) => ["Date", "Month", "Hour"].includes(c.header)));
  assert.equal(touColumns("DAILY")[2]?.header, "Date");
  assert.equal(touColumns("HOUR_OF_DAY")[2]?.value({ ...touRow, hour_of_day: 7 }), "07:00");
  assert.equal(touColumns("MONTHLY")[2]?.value(touRow), "2026-01");
  assert.deepEqual(["PEAK", "OFF_PEAK", "SUPER_OFF_PEAK", "MIXED", "UNCLASSIFIED", "NEW"].map(bucketLabel),
    ["Peak", "Off-peak", "Super off-peak", "Mixed (not allocated)", "No TOU schedule", "NEW"]);
  assert.equal(buildQuery(touQuery({ from: "2026-01-01", to: "2026-01-31", statuses: [], entity: "grids", grain: "HOUR_OF_DAY" })),
    "?date_from=2026-01-01&date_to=2026-01-31&entity=grid&grain=HOUR_OF_DAY");
});

test("REP-2: reports take the place and hour filters; an hour filter relabels the peak (Q1)", () => {
  const q = reportQuery({ from: "2026-01-01", to: "2026-01-02", statuses: [], grain: "DAILY", place: { zoneId: 1, pbsId: null, gridId: 3, feederId: null }, hours: { from: 17, to: 23 } });
  assert.deepEqual({ zone: q.zone_id, pbs: q.pbs_id, grid: q.grid_id, feeder: q.feeder_id, hf: q.hour_from, ht: q.hour_to }, { zone: 1, pbs: null, grid: 3, feeder: null, hf: 17, ht: 23 });
  assert.equal(reportQuery({ from: "a", to: "b", statuses: [], hours: { from: null, to: 4 } }).hour_to, null);
  assert.equal(touQuery({ from: "a", to: "b", statuses: [], entity: "zones", grain: "SUMMARY", hours: { from: 6, to: null } }).hour_to, 6);
  assert.equal(rowsHaveHourWindow({}), false);
  assert.equal(rowsHaveHourWindow({ filters: { hour_from: null, hour_to: null } }), false);
  assert.equal(rowsHaveHourWindow({ filters: { hour_from: 8, hour_to: 9 } }), true);
  const plain = DAILY_COLUMNS.map((c) => c.header);
  const windowed = forHourWindow(DAILY_COLUMNS, true).map((c) => c.header);
  assert.ok(plain.includes("Peak demand (MW, official)") && !windowed.includes("Peak demand (MW, official)"));
  assert.ok(windowed.includes("Highest in selected hours (MW, official)") && windowed.includes("Hour of highest"));
  assert.ok(forHourWindow(MONTHLY_COLUMNS, true).some((c) => c.header === "Date of highest"));
  assert.deepEqual(forHourWindow(DAILY_COLUMNS, false), DAILY_COLUMNS);
  assert.equal(windowed.length, plain.length);
});

test("REP-2 R-3: the feeder level and the whole-period detail", () => {
  assert.equal(exportEntity("feeders"), "feeder");
  assert.equal(exportEntity("grids"), "grid");
  assert.equal(maxDaysFor("PERIOD"), 366);
  const headers = PERIOD_COLUMNS.map((c) => c.header);
  assert.deepEqual(headers.slice(0, 4), ["Code", "Name", "Days reporting", "Hours reporting"]);
  assert.ok(!headers.includes("Month") && !headers.includes("Date") && headers.includes("Peak date"));
  assert.ok(forHourWindow(PERIOD_COLUMNS, true).some((c) => c.header === "Highest in selected hours (MW, official)"));
});

test("REP-2 R-4: the export query names the report kind and carries the screen's filters", () => {
  const f = { from: "2026-01-01", to: "2026-01-02", statuses: ["APPROVED"], place: { zoneId: 1, pbsId: null, gridId: null, feederId: 9 }, hours: { from: 8, to: 9 } };
  const entity = exportQuery("entity", { ...f, grain: "PERIOD", entity: "feeders" });
  assert.deepEqual([entity.kind, entity.entity, entity.grain, entity.tou_grain, entity.group_by], ["entity", "feeder", "PERIOD", undefined, undefined]);
  assert.deepEqual([entity.zone_id, entity.feeder_id, entity.hour_from, entity.hour_to, entity.status], [1, 9, 8, 9, ["APPROVED"]]);
  const tou = exportQuery("tou", { ...f, grain: "DAILY", entity: "zones", touGrain: "HOUR_OF_DAY" });
  assert.deepEqual([tou.kind, tou.entity, tou.grain, tou.tou_grain], ["tou", "zone", undefined, "HOUR_OF_DAY"]);
  const comp = exportQuery("completeness", { ...f, groupBy: "grid", entity: "pbs" });
  assert.deepEqual([comp.kind, comp.group_by, comp.entity], ["completeness", "grid", undefined]);
  assert.deepEqual([exportQuery("missing", f).kind, exportQuery("quality", f).zone_id], ["missing", 1]);
  assert.equal(exportLimitNote(), "Up to 200,000 rows in CSV, 20,000 in Excel and 5,000 in PDF.");
});
