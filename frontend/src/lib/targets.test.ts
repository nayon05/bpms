import assert from "node:assert/strict";
import { test } from "node:test";
import type { TargetDefinition } from "../api/types.ts";
import {
  EMPTY_TARGET_FORM, formFromTarget, hourConventionExample, isKnownTimezone, parseApproval, parseQualityForm, parseTargetForm, qualityBanner,
  qualityPbsView, targetActions, toUpdateBody, validateRetireReason, withOfficialDemand, type QualityForm, type TargetFormValues,
} from "./targets.ts";
import { makeUser } from "./testing.ts";

const DASH = "\u2014";
const good: TargetFormValues = {
  ...EMPTY_TARGET_FORM, name: "pbs-demand", description: "Operator-entered demand per feeder", source_semantics: "OPERATOR_ENTERED",
  column: "received_from_grid_mw", feeder_aggregation: "SUM", eligible_statuses: ["APPROVED", "LOCKED"],
};

test("actions per status and permission", () => {
  const admin = makeUser("SUPER_ADMIN");
  assert.deepEqual(targetActions({ status: "DRAFT" }, admin), ["EDIT", "DELETE", "APPROVE"]);
  assert.deepEqual(targetActions({ status: "APPROVED" }, admin), ["RETIRE", "NEW_VERSION"]);
  assert.deepEqual(targetActions({ status: "RETIRED" }, admin), ["NEW_VERSION"]);
  for (const role of ["PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"] as const) {
    for (const status of ["DRAFT", "APPROVED", "RETIRED"]) assert.deepEqual(targetActions({ status }, makeUser(role)), [], `${role}/${status}`);
  }
  assert.deepEqual(targetActions({ status: "DRAFT" }, null), []);
});

test("a valid form becomes a structured body with a COLUMN spec and no hour convention", () => {
  const r = parseTargetForm(good);
  assert.ok(r.ok);
  assert.deepEqual(r.value, {
    name: "pbs-demand", description: "Operator-entered demand per feeder", source_semantics: "OPERATOR_ENTERED",
    spec: { type: "COLUMN", column: "received_from_grid_mw" }, feeder_aggregation: "SUM", eligible_statuses: ["APPROVED", "LOCKED"], timezone: "Asia/Dhaka",
  });
  assert.ok(!("hour_convention" in r.value));
});

test("business choices start blank and are required (nothing is assumed)", () => {
  const r = parseTargetForm(EMPTY_TARGET_FORM);
  assert.ok(!r.ok);
  for (const k of ["name", "description", "source_semantics", "feeder_aggregation", "eligible_statuses"] as const) assert.ok(r.errors[k], k);
  assert.equal(EMPTY_TARGET_FORM.source_semantics, "");
  assert.equal(EMPTY_TARGET_FORM.feeder_aggregation, "");
  assert.deepEqual(EMPTY_TARGET_FORM.eligible_statuses, []);
});

test("name pattern and length mirror the backend", () => {
  const bad = (name: string) => { const r = parseTargetForm({ ...good, name }); assert.ok(!r.ok && r.errors.name, name); };
  bad("has space"); bad("slash/name"); bad("x".repeat(101)); bad("   ");
  assert.ok(parseTargetForm({ ...good, name: "A.b_c-9" }).ok);
});

test("description needs at least 10 characters once trimmed", () => {
  const r = parseTargetForm({ ...good, description: "  short   " });
  assert.ok(!r.ok && r.errors.description);
});

test("a derived target needs linear terms; a measured one needs a column", () => {
  const derived = parseTargetForm({ ...good, source_semantics: "DERIVED", column: "", terms: [{ column: "received_from_grid_mw", coefficient: "1" }, { column: "loadshed_mw", coefficient: "-1" }] });
  assert.ok(derived.ok);
  assert.deepEqual(derived.value.spec, { type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }, { column: "loadshed_mw", coefficient: -1 }] });
  const none = parseTargetForm({ ...good, source_semantics: "DERIVED", terms: [] });
  assert.ok(!none.ok && none.errors.spec);
  const noCol = parseTargetForm({ ...good, column: "" });
  assert.ok(!noCol.ok && noCol.errors.spec);
});

test("timezone must be a real IANA zone", () => {
  assert.ok(isKnownTimezone("Asia/Dhaka"));
  assert.ok(!isKnownTimezone("Mars/Olympus"));
  assert.ok(!isKnownTimezone(" "));
  const r = parseTargetForm({ ...good, timezone: "Nowhere/City" });
  assert.ok(!r.ok && r.errors.timezone);
});

test("eligible statuses must come from the entry workflow and at least one", () => {
  const r = parseTargetForm({ ...good, eligible_statuses: ["APPROVED", "NOPE"] });
  assert.ok(!r.ok && r.errors.eligible_statuses);
});

test("an optional hour convention is sent only when chosen; hour-ending is refused (U-1/U-2)", () => {
  const r = parseTargetForm({ ...good, hour_convention: "HOUR_BEGINNING" });
  assert.ok(r.ok && r.value.hour_convention === "HOUR_BEGINNING");
  const ending = parseTargetForm({ ...good, hour_convention: "HOUR_ENDING" });
  assert.ok(!ending.ok && ending.errors.hour_convention);
  const bad = parseTargetForm({ ...good, hour_convention: "MIDDLE" });
  assert.ok(!bad.ok && bad.errors.hour_convention);
});

test("update bodies drop the name (definitions cannot be renamed)", () => {
  const r = parseTargetForm(good);
  assert.ok(r.ok);
  assert.ok(!("name" in toUpdateBody(r.value)));
  assert.equal(toUpdateBody(r.value).feeder_aggregation, "SUM");
});

test("editing a draft: a cleared hour convention is sent as null, a chosen one is kept", () => {
  const cleared = parseTargetForm({ ...good, hour_convention: "" });
  assert.ok(cleared.ok);
  assert.equal(toUpdateBody(cleared.value).hour_convention, null);
  const chosen = parseTargetForm({ ...good, hour_convention: "HOUR_BEGINNING" });
  assert.ok(chosen.ok);
  assert.equal(toUpdateBody(chosen.value).hour_convention, "HOUR_BEGINNING");
});

const target = (over: Partial<TargetDefinition>): TargetDefinition => ({
  id: 3, name: "pbs-demand", version: 2, description: "Operator-entered demand per feeder", source_semantics: "DERIVED",
  spec: { type: "LINEAR", terms: [{ column: "received_from_grid_mw", coefficient: 1 }, { column: "loadshed_mw", coefficient: 0.5 }] },
  feeder_aggregation: "MEAN", eligible_statuses: ["APPROVED"], hour_convention: null, timezone: "Asia/Dhaka", status: "APPROVED",
  created_by: 1, approved_by: 2, approved_at: "2026-10-01T00:00:00Z", approval_note: "ref", retired_at: null, created_at: "", updated_at: "", ...over,
});

test("form values round-trip from an existing definition (for edit and new version)", () => {
  const f = formFromTarget(target({}));
  assert.equal(f.name, "pbs-demand");
  assert.deepEqual(f.terms, [{ column: "received_from_grid_mw", coefficient: "1" }, { column: "loadshed_mw", coefficient: "0.5" }]);
  assert.equal(f.hour_convention, "");
  const again = parseTargetForm(f);
  assert.ok(again.ok);
  assert.deepEqual(again.value.spec, target({}).spec);
  const col = formFromTarget(target({ source_semantics: "MEASURED", spec: { type: "COLUMN", column: "demand_mw" }, hour_convention: "HOUR_ENDING" }));
  assert.equal(col.column, "demand_mw");                       // an old definition is shown as stored, never silently changed
  assert.equal(col.hour_convention, "HOUR_ENDING");
  const again2 = parseTargetForm(col);
  assert.ok(!again2.ok && /mixes historical operator-entered demand/.test(again2.errors.spec ?? ""));   // ...but cannot be saved
});

test("the official demand preset fills only the formula fields", () => {
  const v = withOfficialDemand({ ...good, source_semantics: "OPERATOR_ENTERED", column: "demand_mw", feeder_aggregation: "MAX" });
  assert.equal(v.name, good.name);
  assert.equal(v.description, good.description);
  assert.deepEqual(v.eligible_statuses, good.eligible_statuses);
  assert.equal(v.hour_convention, good.hour_convention);
  assert.equal(v.source_semantics, "DERIVED");
  assert.equal(v.column, "");
  assert.equal(v.feeder_aggregation, "SUM");
  const r = parseTargetForm(v);
  assert.ok(r.ok);
  assert.deepEqual(r.value.spec, { type: "LINEAR", terms: [
    { column: "local_generation_mw", coefficient: 1 }, { column: "received_from_grid_mw", coefficient: 1 },
    { column: "loadshed_mw", coefficient: 1 }, { column: "loss_mw", coefficient: 1 }] });
});

test("approval: the sign-off note and an EXPLICIT hour convention are both required", () => {
  const empty = parseApproval("", "");
  assert.ok(!empty.ok && empty.errors.approval_note === "Required" && empty.errors.hour_convention);
  const shortNote = parseApproval("too short", "HOUR_BEGINNING");
  assert.ok(!shortNote.ok && shortNote.errors.approval_note && !shortNote.errors.hour_convention);
  const noConv = parseApproval("Minutes of the 2026-10-20 meeting", "");
  assert.ok(!noConv.ok && noConv.errors.hour_convention);
  const ok = parseApproval("  Minutes of the 2026-10-20 meeting  ", "HOUR_BEGINNING");
  assert.ok(ok.ok);
  assert.deepEqual(ok.value, { approval_note: "Minutes of the 2026-10-20 meeting", hour_convention: "HOUR_BEGINNING" });
  assert.ok(!parseApproval("Minutes of the 2026-10-20 meeting", "HOUR_ENDING").ok);   // U-1/U-2
});

test("hour convention examples state what hour 0 means", () => {
  assert.match(hourConventionExample("HOUR_BEGINNING"), /Hour 0 is 00:00 to 01:00/);
  assert.match(hourConventionExample("HOUR_ENDING"), /hour 0 is 23:00 to 24:00 of the previous date/);
  assert.equal(hourConventionExample(""), "");
});

test("retire reason: 5 characters minimum", () => {
  assert.ok(validateRetireReason("  ab "));
  assert.equal(validateRetireReason("superseded by v3"), null);
  assert.ok(validateRetireReason("x".repeat(501)));
});

const qform: QualityForm = { target_definition_id: "3", pbs_id: "5", date_from: "2026-07-01", date_to: "2026-10-01", hour_convention: "", partial_policy: "drop" };

test("quality query: a target that records its convention sends no override", () => {
  const r = parseQualityForm({ ...qform, hour_convention: "HOUR_ENDING" }, true);
  assert.ok(r.ok);
  assert.deepEqual(r.value, { target_definition_id: 3, pbs_id: 5, date_from: "2026-07-01", date_to: "2026-10-01", partial_policy: "drop" });
});

test("quality query: without a recorded convention an explicit override is required", () => {
  const missing = parseQualityForm(qform, false);
  assert.ok(!missing.ok && missing.errors.hour_convention);
  const ok = parseQualityForm({ ...qform, hour_convention: "HOUR_BEGINNING" }, false);
  assert.ok(ok.ok && ok.value.hour_convention === "HOUR_BEGINNING");
});

test("quality query: ids, dates, range limit and policy are validated", () => {
  const r = parseQualityForm({ ...qform, target_definition_id: "", pbs_id: "x", date_from: "", date_to: "2026-13-01", partial_policy: "maybe" }, true);
  assert.ok(!r.ok);
  assert.deepEqual(Object.keys(r.errors).sort(), ["date_from", "date_to", "partial_policy", "pbs_id", "target_definition_id"]);
  const rev = parseQualityForm({ ...qform, date_from: "2026-10-02" }, true);
  assert.ok(!rev.ok && rev.errors.date_to);
  const long = parseQualityForm({ ...qform, date_from: "2025-01-01" }, true);        // 639 days > 400
  assert.ok(!long.ok && /400/.test(long.errors.date_to ?? ""));
  assert.ok(parseQualityForm({ ...qform, date_from: "2025-09-02", date_to: "2026-10-05" }, true).ok);   // exactly 400 days
});

test("quality view: dashes for anything missing, never zeros", () => {
  const v = qualityPbsView({ pbs_id: 5, slots: 100, usable_hours: 90, completeness_pct: 90, status_counts: { COMPLETE: 90, MISSING: 10 },
    longest_gap_hours: 4, zero_values: 0, negative_values: 0, flat_runs_ge_24h: 1, value_min: 1.5, value_mean: 3.2, value_max: 6,
    coverage_change_dates: ["2026-09-01"], first_ts: "a", last_ts: "b", history: { span_days: 100, less_than_one_year: true, note: "Less than one full year" } });
  assert.equal(v.completeness, "90.0%");
  assert.equal(v.valueRange, "1.5 to 6 MW (mean 3.2)");
  assert.equal(v.zeroValues, "0");                                   // a real zero stays a zero
  assert.deepEqual(v.statusCounts.map((s) => s.value), ["90", DASH, "10", DASH]);   // absent statuses are dashes
  assert.deepEqual(v.coverageChanges, ["2026-09-01"]);
  assert.ok(v.lessThanOneYear);
  const empty = qualityPbsView({});
  assert.equal(empty.completeness, DASH);
  assert.equal(empty.valueRange, DASH);
  assert.equal(empty.slots, DASH);
  assert.equal(empty.longestGap, DASH);
  assert.equal(empty.pbsId, null);
  assert.deepEqual(empty.coverageChanges, []);
});

test("banner: only an APPROVED definition is presented as official; others are EXPERIMENTAL", () => {
  const base = { target: { id: 3, name: "pbs-demand", version: 2, status: "APPROVED" }, hour_convention_used: "HOUR_ENDING", hour_convention_source: "target" };
  const official = qualityBanner({ ...base, official: true, experimental: false });
  assert.equal(official.tone, "official");
  const draft = qualityBanner({ ...base, target: { ...base.target, status: "DRAFT" }, official: false, experimental: true, hour_convention_source: "request_override" });
  assert.equal(draft.tone, "experimental");
  assert.match(draft.text, /^EXPERIMENTAL:/);
  assert.match(draft.text, /not official demand/);
  assert.match(draft.text, /this exploration only/);
  // inconsistent flags never produce an "official" banner
  assert.equal(qualityBanner({ ...base, official: true, experimental: true }).tone, "experimental");
});
