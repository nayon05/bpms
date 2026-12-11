import assert from "node:assert/strict";
import test from "node:test";
import {
  badgeText, isUnread, markRead, notificationSources, openFlagsNotification, parseReadState, pipelineNotifications,
  reviewNotification, reviewWindow, sortNotifications, unreadCount,
} from "./notifications.ts";
import { canAccessPath } from "./permissions.ts";
import { makeUser } from "./testing.ts";

test("sources follow the permissions that open the linked pages", () => {
  assert.deepEqual(notificationSources(makeUser("SUPER_ADMIN")), { reviewQueue: true, openFlags: true, pipeline: true });
  const viewer = notificationSources(makeUser("PBS_REPORT_VIEWER", 4));
  assert.equal(viewer.reviewQueue, false);
  assert.equal(viewer.pipeline, false);
  assert.deepEqual(notificationSources(null), { reviewQueue: false, openFlags: false, pipeline: false });
  assert.deepEqual(notificationSources({ ...makeUser("SUPER_ADMIN"), must_change_password: true }), { reviewQueue: false, openFlags: false, pipeline: false });
  assert.deepEqual(notificationSources(makeUser("PBS_OPERATOR", null)), { reviewQueue: false, openFlags: false, pipeline: false });
});

test("every notification links to a page its own source permission opens", () => {
  const admin = makeUser("SUPER_ADMIN");
  const items = [
    reviewNotification(3, null)!, openFlagsNotification(2, { id: 9, created_at: "2026-12-10T05:00:00Z" })!,
    ...pipelineNotifications({ as_of: "2026-12-11T00:00:00Z", alerts: [{ code: "X", severity: "critical", message: "m" }] }),
  ];
  for (const n of items) assert.ok(canAccessPath(admin, n.href.split("?")[0]!), n.href);
});

test("nothing to report means no notification, never a zero-count one", () => {
  assert.equal(reviewNotification(0, null), null);
  assert.equal(openFlagsNotification(0, undefined), null);
  assert.deepEqual(pipelineNotifications({ as_of: "2026-12-11T00:00:00Z", alerts: [] }), []);
});

test("messages count correctly in singular and plural", () => {
  assert.match(reviewNotification(1, null)!.message, /^1 submitted entry .* is waiting/);
  assert.match(reviewNotification(4, null)!.message, /^4 submitted entries .* are waiting/);
  assert.match(openFlagsNotification(1, undefined)!.message, /^1 data flag needs/);
});

test("the review window matches the review page's default (last 7 days)", () => {
  assert.deepEqual(reviewWindow("2026-12-11"), { from: "2026-12-05", to: "2026-12-11" });
});

test("a read notification becomes unread again when its content changes", () => {
  const a = reviewNotification(3, null)!;
  const read = markRead({}, [a], [a]);
  assert.equal(isUnread(a, read), false);
  assert.equal(isUnread(reviewNotification(4, null)!, read), true);
  assert.equal(isUnread(openFlagsNotification(2, { id: 10, created_at: "x" })!, markRead({}, [openFlagsNotification(2, { id: 9, created_at: "x" })!], [])), true);
});

test("marking read drops entries for notifications that are gone", () => {
  const a = reviewNotification(3, null)!;
  const b = openFlagsNotification(1, undefined)!;
  const read = markRead({ "pipeline.OLD": "x", [a.id]: "old" }, [b], [a, b]);
  assert.deepEqual(read, { [a.id]: "old", [b.id]: b.signature });
  assert.equal(unreadCount([a, b], read), 1);
});

test("stored read state is never trusted", () => {
  assert.deepEqual(parseReadState(null), {});
  assert.deepEqual(parseReadState("not json"), {});
  assert.deepEqual(parseReadState("[1,2]"), {});
  assert.deepEqual(parseReadState('{"a":"1","b":2}'), { a: "1" });
});

test("most severe first, then newest", () => {
  const sorted = sortNotifications([
    reviewNotification(1, "2026-12-11T10:00:00Z")!,
    ...pipelineNotifications({ as_of: "2026-12-01T00:00:00Z", alerts: [{ code: "W", severity: "warning", message: "w" }, { code: "C", severity: "critical", message: "c" }] }),
    openFlagsNotification(1, { id: 1, created_at: "2026-12-11T12:00:00Z" })!,
  ]);
  assert.deepEqual(sorted.map((n) => n.id), ["pipeline.C", "anomalies.open", "pipeline.W", "entries.submitted"]);
});

test("badge text caps at 9+", () => {
  assert.equal(badgeText(1), "1");
  assert.equal(badgeText(9), "9");
  assert.equal(badgeText(12), "9+");
});
