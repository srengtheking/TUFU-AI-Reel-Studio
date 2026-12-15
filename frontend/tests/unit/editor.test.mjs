import assert from "node:assert/strict";
import test from "node:test";
import * as ops from "../../src/editor/ops.js";

const scene = (id, duration, more = {}) => ({ id, duration, narration: "", transition: "cut", ...more });
const project = (...scenes) => ({ title: "", lang: "en", scenes, options: {} });

test("scenes start at the sum of the lengths before them", () => {
  const p = project(scene("a", 2.5), scene("b", 4), scene("c", 1));
  assert.deepEqual(ops.layout(p.scenes), { starts: [0, 2.5, 6.5], total: 7.5 });
  assert.deepEqual(ops.sceneAt(p.scenes, 3), { index: 1, offset: 0.5 });
  assert.equal(ops.sceneAt(p.scenes, 99).index, 2);
});
test("splitting keeps the length, the words, the cues and the clip position", () => {
  const p = project(scene("a", 8, { narration: "One two three. Four five six.", trim_start: 1, speed: 2, overlay_text: "T", caption_cues: [{ start: 0, end: 3, text: "x" }, { start: 3, end: 6, text: "y" }] }));
  const [l, r] = ops.splitAt(p, 4).scenes;
  assert.equal(l.duration + r.duration, 8);
  assert.equal(`${l.narration} ${r.narration}`, "One two three. Four five six.");
  assert.equal(r.trim_start, 9); // 1 s + 4 s at double speed
  assert.equal(r.overlay_text, "");
  assert.deepEqual(l.caption_cues, [{ start: 0, end: 3, text: "x" }, { start: 3, end: 4, text: "y" }]);
  assert.deepEqual(r.caption_cues, [{ start: 0, end: 2, text: "y" }]);
  assert.notEqual(l.id, r.id);
});
test("a cut too close to an edge changes nothing", () => {
  const p = project(scene("a", 3));
  assert.equal(ops.splitAt(p, 0.4), p);
  assert.equal(ops.splitAt(p, 2.6), p);
});
test("Khmer text is split between words and never inside a letter cluster", () => {
  const text = "ទឹកជាទម្លាប់ដ៏សាមញ្ញបំផុតសម្រាប់សុខភាពរបស់យើង";
  const [a, b] = ops.splitText(text, 0.5, "km");
  assert.equal(a + b, text);
  assert.ok(a && b);
  assert.ok(!/^[឴-៓]/.test(b), "second half starts with a combining sign");
});
test("trimming respects the limits and the start of a video", () => {
  const p = project(scene("a", 5, { trim_start: 2 }));
  assert.equal(ops.trim(p, 0, "end", -99).scenes[0].duration, ops.MIN_SCENE);
  const longer = ops.trim(p, 0, "start", -10, true).scenes[0];
  assert.deepEqual([longer.duration, longer.trim_start], [7, 0]);
  const shorter = ops.trim(p, 0, "start", 1, true).scenes[0];
  assert.deepEqual([shorter.duration, shorter.trim_start], [4, 3]);
});
test("move, duplicate, insert and remove", () => {
  const p = project(scene("a", 1), scene("b", 1), scene("c", 1));
  const ids = (x) => x.scenes.map((s) => s.id).join("");
  assert.equal(ids(ops.moveScene(p, 0, 2)), "bca");
  assert.equal(ops.moveScene(p, 1, 1), p);
  assert.equal(ops.duplicateScene(p, 1).scenes.length, 4);
  assert.equal(ids(ops.insertScene(p, scene("x", 1), 1)), "axbc");
  assert.equal(ids(ops.removeScene(p, 1)), "ac");
  const one = project(scene("a", 1));
  assert.equal(ops.removeScene(one, 0), one);
});
test("sound effects are added, moved and removed", () => {
  let p = ops.addSfx(project(scene("a", 5)), "s1", 1.234);
  assert.deepEqual(ops.sfxOf(p), [{ asset_id: "s1", start: 1.2, volume: 0.8 }]);
  p = ops.updateSfx(p, 0, { start: -4 });
  assert.equal(ops.sfxOf(p)[0].start, 0);
  assert.equal(ops.sfxOf(ops.removeSfx(p, 0)).length, 0);
});
test("undo and redo; typing is one step", () => {
  let h = ops.createHistory(1);
  h = ops.commit(h, 2, "title");
  h = ops.commit(h, 3, "title");
  h = ops.commit(h, 4);
  h = ops.undo(h);
  assert.equal(h.present, 3);
  h = ops.undo(h);
  assert.equal(h.present, 1);
  assert.equal(ops.undo(h), h);
  h = ops.redo(ops.redo(h));
  assert.equal(h.present, 4);
  assert.equal(ops.redo(h), h);
  assert.equal(ops.commit(ops.undo(h), 9).future.length, 0);
});
test("draft captions cover the whole scene in order", () => {
  const c = ops.captionsOf(scene("a", 6, { narration: "Drink one glass when you wake up. Keep a bottle on your desk, and take it with you." }));
  assert.ok(c.length >= 2);
  assert.equal(c[0].start, 0);
  assert.equal(c.at(-1).end, 6);
});
