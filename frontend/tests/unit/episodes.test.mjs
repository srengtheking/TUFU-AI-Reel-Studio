import assert from "node:assert/strict";
import test from "node:test";
import { cutsAfter, parseTime } from "../../src/lib/episodes.js";

test("times are read as people write them", () => {
  assert.equal(parseTime("10:30"), 630);
  assert.equal(parseTime("1:05:00.5"), 3900.5);
  assert.equal(parseTime(" 95 "), 95);
  for (const wrong of ["", "ten", "1:2:3:4", "-5", "5:"]) assert.equal(parseTime(wrong), null);
});

test("one boundary moves or disappears, the others stay", () => {
  const parts = [{ id: "a", end: 10 }, { id: "b", end: 20 }, { id: "c", end: 30 }];
  assert.deepEqual(cutsAfter(parts, "a", 12), [12, 20]);
  assert.deepEqual(cutsAfter(parts, "b", null), [10]);
});
