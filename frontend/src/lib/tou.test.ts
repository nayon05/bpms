import assert from "node:assert/strict";
import test from "node:test";
import {
  bandEndLabel, bandRangeLabel, bandsBody, bandToRow, categoryLabel, coverageProblems, dayTypeLabel, describeProblem, hhmmToMinute, historyEventLabel,
  holidayBody, holidayProblems, isRetroactive, MAX_BANDS, minuteToHhmm, optionalReasonProblem, rowCrossesMidnight, rowProblem, rowProblems,
  rowsCoverageProblems, rowToBand, sortBands, versionActions, versionStatusLabel, type Band, type BandRow,
} from "./tou.ts";

const row = (start: string, end: string, o: Partial<BandRow> = {}): BandRow => ({ day_type: "NORMAL", category: "PEAK", start, end, ...o });
const band = (start_minute: number, duration_minutes: number, o: Partial<Band> = {}): Band => ({ day_type: "NORMAL", category: "OFF_PEAK", start_minute, duration_minutes, ...o });

test("HH:MM <-> minutes, with 24:00 only as an end", () => {
  assert.equal(minuteToHhmm(0), "00:00");
  assert.equal(minuteToHhmm(1020), "17:00");
  assert.equal(minuteToHhmm(1440), "24:00");
  assert.equal(hhmmToMinute("17:30"), 1050);
  assert.equal(hhmmToMinute(" 24:00 "), 1440);
  for (const bad of ["24:01", "25:00", "7:00", "07:60", "0700", "", "ab:cd"]) assert.equal(hhmmToMinute(bad), null, bad);
  assert.match(rowProblem(row("24:00", "06:00")) ?? "", /cannot start at 24:00/);
});

test("an end after the start is the same day; an end at or before the start crosses midnight", () => {
  assert.deepEqual(rowToBand(row("17:00", "23:00")), { day_type: "NORMAL", category: "PEAK", start_minute: 1020, duration_minutes: 360 });
  assert.deepEqual(rowToBand(row("23:00", "06:00")), { day_type: "NORMAL", category: "PEAK", start_minute: 1380, duration_minutes: 420 });
  assert.deepEqual(rowToBand(row("00:00", "24:00")), { day_type: "NORMAL", category: "PEAK", start_minute: 0, duration_minutes: 1440 });
  assert.deepEqual(rowToBand(row("22:00", "00:00")), { day_type: "NORMAL", category: "PEAK", start_minute: 1320, duration_minutes: 120 });
  assert.equal(rowCrossesMidnight(row("23:00", "06:00")), true);
  assert.equal(rowCrossesMidnight(row("22:00", "00:00")), false, "ending exactly at midnight does not cross it");
  assert.equal(rowCrossesMidnight(row("x", "06:00")), false);
  assert.throws(() => rowToBand(row("06:00", "06:00")));
});

test("an end equal to the start is refused as ambiguous", () => {
  assert.match(rowProblem(row("06:00", "06:00")) ?? "", /00:00 to 24:00/);
  assert.match(rowProblem(row("00:00", "00:00")) ?? "", /00:00 to 24:00/);
  assert.match(rowProblem(row("06:00", "")) ?? "", /end/);
});

test("rows round-trip through bands, and labels show midnight crossings", () => {
  for (const b of [band(0, 1440), band(1020, 360), band(1380, 420), band(1320, 120)]) assert.deepEqual(rowToBand(bandToRow(b)), b);
  assert.equal(bandToRow(band(1320, 120)).end, "24:00");
  assert.equal(bandEndLabel(band(1380, 420)), "06:00 (next day)");
  assert.equal(bandRangeLabel(band(1020, 360)), "17:00–23:00");
  assert.equal(bandRangeLabel(band(0, 1440)), "00:00–24:00");
});

test("two bands of one day type starting together are flagged; different day types may share a start", () => {
  const problems = rowProblems([row("00:00", "17:00"), row("00:00", "06:00"), row("00:00", "24:00", { day_type: "HOLIDAY" }), row("bad", "06:00")]);
  assert.deepEqual([...problems.keys()], [1, 3]);
  assert.match(problems.get(1) ?? "", /row 1/);
});

test("the body is sorted (normal first, then by start) and refuses invalid or too many rows", () => {
  const body = bandsBody([row("17:00", "23:00", { day_type: "HOLIDAY" }), row("23:00", "17:00"), row("17:00", "23:00")]);
  assert.deepEqual(body.bands.map((b) => [b.day_type, b.start_minute]), [["NORMAL", 1020], ["NORMAL", 1380], ["HOLIDAY", 1020]]);
  assert.throws(() => bandsBody([row("x", "y")]));
  assert.throws(() => bandsBody(Array.from({ length: MAX_BANDS + 1 }, (_, i) => row(minuteToHhmm(i), minuteToHhmm(i + 1)))));
  assert.deepEqual(sortBands([band(60, 1, { day_type: "HOLIDAY" }), band(30, 1)]).map((b) => b.start_minute), [30, 60]);
});

test("coverage mirrors the server: a full day is valid, gaps and overlaps are reported with their minutes", () => {
  assert.deepEqual(coverageProblems([band(0, 1020), band(1020, 360, { category: "PEAK" }), band(1380, 60)]), []);
  assert.deepEqual(coverageProblems([band(1380, 1440 - 360), band(1020, 360)]), [], "a midnight-crossing band completes the day");
  assert.deepEqual(coverageProblems([band(0, 600), band(660, 780)]), [{ kind: "GAP", day_type: "NORMAL", from_minute: 600, to_minute: 660 }]);
  assert.deepEqual(coverageProblems([band(0, 700), band(600, 840)]), [{ kind: "OVERLAP", day_type: "NORMAL", from_minute: 600, to_minute: 700 }]);
});

test("normal bands are required; holiday bands are optional but, when present, must cover the day too", () => {
  assert.deepEqual(coverageProblems([]), [{ kind: "MISSING_NORMAL", day_type: "NORMAL", from_minute: null, to_minute: null }]);
  const onlyHoliday = coverageProblems([band(0, 1440, { day_type: "HOLIDAY" })]);
  assert.deepEqual(onlyHoliday.map((p) => p.kind), ["MISSING_NORMAL"]);
  const partialHoliday = coverageProblems([band(0, 1440), band(0, 720, { day_type: "HOLIDAY" })]);
  assert.deepEqual(partialHoliday, [{ kind: "GAP", day_type: "HOLIDAY", from_minute: 720, to_minute: 1440 }]);
});

test("the editor preview ignores rows that have their own problem", () => {
  assert.deepEqual(rowsCoverageProblems([row("00:00", "24:00"), row("bad", "01:00")]), []);
  assert.equal(rowsCoverageProblems([row("bad", "01:00")])[0]?.kind, "MISSING_NORMAL");
});

test("problems are described in plain words with local times", () => {
  assert.equal(describeProblem({ kind: "GAP", day_type: "NORMAL", from_minute: 600, to_minute: 660 }), "Not covered on normal days (weekends included): 10:00–11:00.");
  assert.equal(describeProblem({ kind: "OVERLAP", day_type: "HOLIDAY", from_minute: 0, to_minute: 1440 }), "Covered more than once on holidays: 00:00–24:00.");
  assert.match(describeProblem({ kind: "MISSING_NORMAL", day_type: "NORMAL", from_minute: null, to_minute: null }), /no bands for normal days/);
});

test("lifecycle: drafts are edited and activated, active versions are retired and assigned, retired ones are read-only", () => {
  assert.deepEqual(versionActions("DRAFT", true), { editBands: true, activate: true, retire: false, assignable: false });
  assert.deepEqual(versionActions("ACTIVE", true), { editBands: false, activate: false, retire: true, assignable: true });
  assert.deepEqual(versionActions("RETIRED", true), { editBands: false, activate: false, retire: false, assignable: false });
  assert.deepEqual(versionActions("DRAFT", false), { editBands: false, activate: false, retire: false, assignable: false });
  assert.deepEqual(versionActions("ACTIVE", false), { editBands: false, activate: false, retire: false, assignable: true });
});

test("labels are plain and unknown values are shown as is", () => {
  assert.deepEqual(["PEAK", "OFF_PEAK", "SUPER_OFF_PEAK", "X"].map(categoryLabel), ["Peak", "Off-peak", "Super off-peak", "X"]);
  assert.deepEqual(["DRAFT", "ACTIVE", "RETIRED", "X"].map(versionStatusLabel), ["Draft", "Active", "Retired", "X"]);
  assert.match(dayTypeLabel("NORMAL"), /weekends included/);
  assert.equal(historyEventLabel("CANCELLED"), "Cancelled");
  assert.equal(historyEventLabel("NEW_EVENT"), "NEW_EVENT");
});

test("holidays: today or earlier is retroactive and needs a reason; a future date does not", () => {
  const today = "2026-12-09";
  assert.equal(isRetroactive("2026-12-09", today), true);
  assert.equal(isRetroactive("2026-12-10", today), false);
  assert.match(holidayProblems({ holiday_date: "2026-12-01", name: "Victory Day", reason: " " }, today).reason ?? "", /retroactive/);
  assert.deepEqual(holidayProblems({ holiday_date: "2026-12-16", name: "Victory Day", reason: "" }, today), { holiday_date: null, name: null, reason: null });
  const bad = holidayProblems({ holiday_date: "", name: "  ", reason: "x".repeat(501) }, today);
  assert.ok(bad.holiday_date && bad.name && bad.reason);
  assert.match(holidayProblems({ holiday_date: "2026-12-16", name: "n".repeat(201), reason: "" }, today).name ?? "", /too long/);
  assert.deepEqual(holidayBody({ holiday_date: "2026-12-16", name: " Victory Day ", reason: "  " }), { holiday_date: "2026-12-16", name: "Victory Day", reason: null });
  assert.equal(holidayBody({ holiday_date: "2026-12-01", name: "X", reason: " Late notice " }).reason, "Late notice");
});

test("an optional reason may be empty, otherwise 3 to 500 characters", () => {
  assert.equal(optionalReasonProblem(""), null);
  assert.equal(optionalReasonProblem("   "), null);
  assert.match(optionalReasonProblem("ab") ?? "", /at least 3/);
  assert.equal(optionalReasonProblem("abc"), null);
  assert.match(optionalReasonProblem("x".repeat(501)) ?? "", /too long/);
});
