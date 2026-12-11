import assert from "node:assert/strict";
import { test } from "node:test";
import {
  describeTrainingConflict, EMPTY_TRAINING_FORM, formatDuration, isRunOpen, parseTrainingForm, pollInterval, runDuration, runOutcome, subjectLabel,
  type TrainingForm,
} from "./training.ts";

const TODAY = "2026-10-27";
const form = (patch: Partial<TrainingForm> = {}, adv: Partial<TrainingForm["advanced"]> = {}): TrainingForm =>
  ({ ...EMPTY_TRAINING_FORM, target_definition_id: "3", pbs_id: "5", ...patch, advanced: { ...EMPTY_TRAINING_FORM.advanced, ...adv } });
const DASH = "\u2014";

test("polling only while some run is queued or running", () => {
  assert.equal(pollInterval(undefined), false);
  assert.equal(pollInterval([]), false);
  assert.equal(pollInterval([{ status: "SUCCEEDED" }, { status: "FAILED" }]), false);
  assert.equal(pollInterval([{ status: "SUCCEEDED" }, { status: "QUEUED" }]), 5000);
  assert.equal(pollInterval([{ status: "RUNNING" }], 1000), 1000);
  assert.ok(isRunOpen("RUNNING") && isRunOpen("QUEUED") && !isRunOpen("FAILED"));
});

test("minimal form: only target and PBS, everything else omitted so the server defaults apply", () => {
  const r = parseTrainingForm(form(), TODAY);
  assert.ok(r.ok);
  assert.deepEqual(r.value, { target_definition_id: 3, pbs_id: 5, model_name: "hist_gbr" });
});

test("target and PBS are required", () => {
  const r = parseTrainingForm(form({ target_definition_id: "", pbs_id: " " }), TODAY);
  assert.ok(!r.ok);
  assert.equal(r.errors.target_definition_id, "Required");
  assert.equal(r.errors.pbs_id, "Required");
  const bad = parseTrainingForm(form({ pbs_id: "abc" }), TODAY);
  assert.ok(!bad.ok && bad.errors.pbs_id);
});

test("model name must come from the contract", () => {
  assert.ok(parseTrainingForm(form({ model_name: "xgboost" }), TODAY).ok);
  const r = parseTrainingForm(form({ model_name: "deep_net" }), TODAY);
  assert.ok(!r.ok && r.errors.model_name);
});

test("window rules: valid, reversed, future end, over the limit, and the default end date", () => {
  assert.ok(parseTrainingForm(form({ date_from: "2026-07-01", date_to: "2026-10-01" }), TODAY).ok);
  const rev = parseTrainingForm(form({ date_from: "2026-10-05", date_to: "2026-10-01" }), TODAY);
  assert.ok(!rev.ok && rev.errors.date_from);
  const fut = parseTrainingForm(form({ date_to: "2026-10-28" }), TODAY);
  assert.ok(!fut.ok && fut.errors.date_to);
  assert.ok(parseTrainingForm(form({ date_to: TODAY }), TODAY).ok);                  // today is allowed, tomorrow is not
  const long = parseTrainingForm(form({ date_from: "2024-01-01", date_to: "2026-10-01" }), TODAY);
  assert.ok(!long.ok && /730/.test(long.errors.date_from ?? ""));
  // only a start date: the server ends the window yesterday, so a start of today is after that end
  const open = parseTrainingForm(form({ date_from: TODAY }), TODAY);
  assert.ok(!open.ok && open.errors.date_from);
  assert.ok(parseTrainingForm(form({ date_from: "2026-10-01" }), TODAY).ok);
  const garbage = parseTrainingForm(form({ date_from: "2026-13-40" }), TODAY);
  assert.ok(!garbage.ok && garbage.errors.date_from);
});

test("advanced overrides: blank is omitted, valid values are numbers, bounds mirror EvalOverrides", () => {
  const r = parseTrainingForm(form({}, { max_folds: "5", min_train_days: "30", min_train_rows: "500", horizons: "1, 24" }), TODAY);
  assert.ok(r.ok);
  assert.deepEqual(r.value.eval_overrides, { max_folds: 5, min_train_days: 30, min_train_rows: 500, horizons: [1, 24] });
  const bad = parseTrainingForm(form({}, { max_folds: "21", min_train_days: "13", test_days: "0", step_days: "31", min_train_rows: "99", horizons: "1, 25" }), TODAY);
  assert.ok(!bad.ok);
  assert.deepEqual(Object.keys(bad.errors).sort(), ["horizons", "max_folds", "min_train_days", "min_train_rows", "step_days", "test_days"]);
  const fine = parseTrainingForm(form({}, { max_folds: "20", min_train_days: "14", test_days: "30", step_days: "1", min_train_rows: "100000" }), TODAY);
  assert.ok(fine.ok);
  const frac = parseTrainingForm(form({}, { max_folds: "2.5" }), TODAY);
  assert.ok(!frac.ok && frac.errors.max_folds);
});

test("an advanced override of zero is an error, never silently dropped", () => {
  const r = parseTrainingForm(form({}, { test_days: "0" }), TODAY);
  assert.ok(!r.ok && r.errors.test_days);
});

// Messages from core/db_errors.py (uq_one_open_run) and ml/gate.py (assert_trainable).
test("known 409 messages get friendly wording; others return null", () => {
  assert.equal(describeTrainingConflict("A training run for this target and PBS is already queued or running")?.kind, "ALREADY_OPEN");
  const gate = describeTrainingConflict("Target definition #3 is DRAFT; production training requires APPROVED");
  assert.equal(gate?.kind, "TARGET_NOT_APPROVED");
  assert.match(gate?.text ?? "", /Target definition #3 is DRAFT/);
  assert.equal(describeTrainingConflict("Target definition #4 lacks approval metadata: approved_by")?.kind, "TARGET_NOT_APPROVED");
  assert.equal(describeTrainingConflict("something else"), null);
});

test("durations", () => {
  assert.equal(formatDuration(0), "0 s");
  assert.equal(formatDuration(59_400), "59 s");
  assert.equal(formatDuration(60_000), "1 min");
  assert.equal(formatDuration(200_000), "3 min 20 s");
  assert.equal(formatDuration(3_900_000), "1 h 5 min");
  assert.equal(formatDuration(null), DASH);
  assert.equal(formatDuration(-5), DASH);
  assert.equal(runDuration({ started_at: "2026-10-27T10:00:00Z", finished_at: "2026-10-27T10:03:20Z" }), "3 min 20 s");
  assert.equal(runDuration({ started_at: "2026-10-27T10:00:00Z", finished_at: null }), DASH);
});

test("outcome text: a successful run only makes a CANDIDATE", () => {
  assert.match(runOutcome({ status: "SUCCEEDED", error: null, model_version_id: 12 }), /Candidate model #12.*promoted/);
  assert.equal(runOutcome({ status: "SUCCEEDED", error: null, model_version_id: null }), "Finished without creating a model");
  assert.equal(runOutcome({ status: "FAILED", error: "InsufficientHistoryError: 20 days", model_version_id: null }), "InsufficientHistoryError: 20 days");
  assert.match(runOutcome({ status: "FAILED", error: "  ", model_version_id: null }), /no error text/);
  assert.equal(runOutcome({ status: "QUEUED", error: null, model_version_id: null }), "Waiting for a worker");
  assert.equal(runOutcome({ status: "RUNNING", error: null, model_version_id: null }), "Training and evaluating");
});

test("GF: a feeder subject sends feeder_id only, a PBS subject pbs_id only, and each is required", () => {
  const base = { ...EMPTY_TRAINING_FORM, target_definition_id: "3" };
  const feeder = parseTrainingForm({ ...base, subject: "FEEDER", feeder_id: "11", pbs_id: "5" }, "2026-01-10");
  assert.ok(feeder.ok);
  assert.equal(feeder.value.feeder_id, 11);
  assert.equal("pbs_id" in feeder.value, false);
  const pbs = parseTrainingForm({ ...base, subject: "PBS", feeder_id: "11", pbs_id: "5" }, "2026-01-10");
  assert.ok(pbs.ok);
  assert.equal(pbs.value.pbs_id, 5);
  assert.equal("feeder_id" in pbs.value, false);
  const noFeeder = parseTrainingForm({ ...base, subject: "FEEDER", pbs_id: "5" }, "2026-01-10");
  assert.ok(!noFeeder.ok);
  assert.ok(noFeeder.errors.feeder_id && !noFeeder.errors.pbs_id);
});

test("GF: subject labels name a feeder or a PBS, falling back to the id", () => {
  const pbs = new Map([[5, "P5 Five"]]);
  const feeders = new Map([[11, "F-11 Eleven"]]);
  assert.equal(subjectLabel({ pbs_id: 5, feeder_id: null }, pbs, feeders), "P5 Five");
  assert.equal(subjectLabel({ pbs_id: 6 }, pbs, feeders), "PBS 6");
  assert.equal(subjectLabel({ pbs_id: null, feeder_id: 11 }, pbs, feeders), "Feeder F-11 Eleven");
  assert.equal(subjectLabel({ pbs_id: null, feeder_id: 12 }, pbs, feeders), "Feeder #12");
});
