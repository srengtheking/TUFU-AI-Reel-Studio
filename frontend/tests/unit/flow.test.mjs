import assert from "node:assert/strict";
import test from "node:test";
import { flow } from "../../src/lib/flow.js";

const steps = (...s) => ({ steps: s.map(([kind, status, more]) => ({ kind, status, ...more })) });

test("nothing started: every stage waits", () => {
  assert.deepEqual([...new Set(Object.values(flow({}, null)).map((x) => x.state))], ["waiting"]);
});
test("one render job drives four stages by its real progress", () => {
  const f = flow({}, steps(["script", "done"], ["render", "running"]), { status: "running", progress: 50 });
  assert.deepEqual([f.storyboard.state, f.voice.state, f.video.state, f.sound.state], ["done", "current", "waiting", "waiting"]);
});
test("a failed render stops at the stage it reached", () => {
  const f = flow({}, steps(["render", "failed"]), { status: "failed", progress: 70, message: "boom" });
  assert.deepEqual([f.voice.state, f.video.state, f.video.note, f.sound.state], ["done", "failed", "boom", "waiting"]);
});
test("nothing counts as published before the platform says so", () => {
  const a = (status, post_status) => flow({}, steps(["queue", "done"]), null, { status, targets: [{ approval: "approved", post_status }] });
  assert.equal(a("WAITING_APPROVAL", "waiting_approval").approval.state, "held");
  assert.equal(a("APPROVED", "queued").publishing.state, "waiting");
  assert.equal(a("PUBLISHING", "uploading").publishing.state, "current");
  assert.equal(a("FAILED", "failed").publishing.state, "failed");
  assert.equal(a("PUBLISHED", "published").publishing.state, "done");
});
