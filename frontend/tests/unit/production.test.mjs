import assert from "node:assert/strict";
import test from "node:test";
import { perDay, quotaText, when } from "../../src/lib/production.js";

test("the Gemini sentence fits the real state", () => {
  assert.equal(quotaText({ open: true, resets_at: 1 }, true)[0], "dp_q_open");
  assert.equal(quotaText({ open: false, why: "google", until: 1 }, true)[0], "dp_q_google");
  assert.equal(quotaText({ open: false, why: "google", until: 1 }, false)[0], "dp_q_google_hand");
  assert.equal(quotaText({ open: false, why: "own_limit", until: 1 }, true)[0], "dp_q_own");
  assert.equal(quotaText({ open: false, why: "no_key" }, true)[0], "dp_q_no_key");
  assert.equal(when(0), "");
});

test("episodes per day stay between 1 and 20", () => {
  assert.deepEqual(["", "0", "2.6", "7", "99"].map(perDay), [1, 1, 3, 7, 20]);
});
