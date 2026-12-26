import assert from "node:assert/strict";
import test from "node:test";
import { STEPS, countStates, nextStep } from "../../src/lib/movieSteps.js";

const scene = (start, counts) => ({ start, counts, lines: Object.values(counts).reduce((a, b) => a + b, 0) });

test("the next step follows what is really there", () => {
  const seen = [];
  const at = (facts) => (seen.push(nextStep(facts).step), nextStep(facts));
  at({});
  at({ video: "a" });
  at({ video: "a", film: "p" });
  const ready = { video: "a", film: "p", allowed: true };
  at(ready);
  const lines = { ...ready, lines: 3 };
  at({ ...lines, counts: { total: 3, untranslated: 3 } });
  at({ ...lines, counts: { total: 3, untranslated: 1, waiting: 2 } });
  at({ ...lines, counts: { total: 3, uncast: 1, ready: 2 } });
  at({ ...lines, counts: { total: 3, failed: 1, ready: 2 } });
  at({ ...lines, counts: { total: 3, ready: 3 } });
  assert.deepEqual(seen, STEPS);
  assert.deepEqual(nextStep({ ...lines, counts: { total: 0 } }), { step: "save", again: true });
  assert.equal(nextStep({ ...lines, counts: null }).step, null); // loading: no step is claimed
});

test("Development Mode counts only the first episodes", () => {
  const film = [scene(0, { ready: 4 }), scene(100, { untranslated: 9 })];
  assert.deepEqual(countStates(film, 100), { total: 4, ready: 4 });
  assert.equal(countStates(film).total, 13);
});
