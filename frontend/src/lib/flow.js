// State of every stage of the autopilot for one planned video, read only from recorded tasks, its render job and its approval.
import { isActive } from "../api.js";

const TASK = {
  done: "done",
  running: "current",
  waiting: "held",
  failed: "failed",
  skipped: "skipped",
  pending: "waiting",
};
// Four production stages are one render job; its progress tells which of them is running (see app/autoreel.py).
const RENDER = {
  storyboard: [0, 42],
  voice: [42, 62],
  video: [62, 83],
  sound: [83, 100],
};
export const WAITING_FOR_YOU = [
  "WAITING_APPROVAL",
  "PARTIALLY_APPROVED",
  "CHANGES_REQUESTED",
];

const of = (task) =>
  task
    ? {
        state: TASK[task.status] || "waiting",
        note: task.error || task.output?.waiting || "",
      }
    : { state: "waiting" };

function renderStage([from, to], task, job) {
  const base = of(task);
  const p = job?.progress ?? 0;
  if (base.state === "done" || job?.status === "done") return { state: "done" };
  if (isActive(job)) {
    if (p >= to) return { state: "done" };
    return job.status === "running" && p >= from
      ? { state: "current", note: `${p}%` }
      : { state: "waiting" };
  }
  if (job?.status === "failed" || base.state === "failed") {
    if (job && p >= to) return { state: "done" };
    return !job || p >= from
      ? { state: "failed", note: job?.message || base.note }
      : { state: "waiting" };
  }
  return base.state === "skipped" ? base : { state: "waiting" };
}

function approvalStage(approval, queued) {
  if (!approval)
    return queued?.status === "done" ? { state: "waiting" } : of(queued);
  const s = approval.status;
  return {
    status: s,
    state: ["REJECTED", "EXPIRED", "FAILED"].includes(s)
      ? "failed"
      : WAITING_FOR_YOU.includes(s)
        ? "held"
        : "done",
  };
}

function publishStage(approval) {
  const posts = (approval?.targets || [])
    .filter((x) => x.approval !== "superseded")
    .map((x) => x.post_status);
  if (!posts.length) return { state: "waiting" };
  if (posts.every((x) => ["published", "draft", "sent_to_inbox"].includes(x)))
    return { state: "done" };
  if (posts.some((x) => x === "uploading" || x === "processing"))
    return { state: "current" };
  return { state: posts.includes("failed") ? "failed" : "waiting" };
}

export function flow(master, item, job, approval) {
  const run = Object.fromEntries(
    (master.run?.tasks || []).map((x) => [x.kind, x]),
  );
  const own = Object.fromEntries((item?.steps || []).map((x) => [x.kind, x]));
  return {
    research: of(run.research),
    plan: of(run.plan),
    script: of(own.script),
    factcheck: of(own.factcheck),
    ...Object.fromEntries(
      Object.entries(RENDER).map(([k, range]) => [
        k,
        renderStage(range, own.render, job),
      ]),
    ),
    qc: of(own.review),
    approval: approvalStage(approval, own.queue),
    publishing: publishStage(approval),
    analytics: of(run.report),
  };
}
