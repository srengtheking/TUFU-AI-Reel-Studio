import assert from "node:assert/strict";
import test from "node:test";
import {
  assignVoice,
  characterVoices,
  checkLines,
} from "../../src/lib/episode.js";

test("casting updates only editable lines and leaves linked performances intact", () => {
  const a = { speaker: "A", voice: null, text: "\u1780", start: 0, end: 1 };
  const lines = [
    a,
    { ...a, voice: "Piseth" },
    { ...a, recording: "take" },
    { ...a, fromVideo: true },
    { ...a, speaker: "?5" },
  ];
  assert.deepEqual([...characterVoices(lines)], [["A", ""]]);
  assert.ok(
    checkLines(lines, 30, true, new Map())[0].errors.includes("an_voice"),
  );
  const result = assignVoice(lines, "A", "Sreymom");
  assert.equal(characterVoices(result).get("A"), "Sreymom");
  assert.deepEqual(result.slice(2), lines.slice(2));
  assert.equal(a.voice, null);
});

import {
  editorPatch,
  movieDocument,
  readings,
  recast,
  regenerate,
  splitCharacter,
} from "../../src/lib/movie.js";

test("project cast survives 2,100 lines and both editors, merge and split preserve cue IDs", () => {
  const draft = {
    title: "A",
    asset_id: "0".repeat(32),
    lines: Array.from({ length: 2100 }, (_, i) => ({
      speaker: "C" + (i % 21),
      voice: i % 21 === 0 ? "Piseth" : "Sreymom",
      start: i * 2,
      end: i * 2 + 1,
      source: "Line",
      text: "",
    })),
  };
  const doc = movieDocument(draft, true);
  assert.equal(doc.characters.length, 21);
  assert.equal(doc.lines[0].character, doc.lines[2079].character);
  const tl = editorPatch(doc, false, "test");
  assert.equal(tl.segments[2079].cast, "male");
  const back = editorPatch(movieDocument(tl, false), true, "test");
  assert.equal(back.lines[2079].voice, "Piseth");
  assert.equal(back.lines[2079].cue_id, doc.lines[2079].id);
  const merged = recast(doc, doc.characters[0].id, doc.characters[1].id);
  assert.equal(merged.characters.length, 20);
  assert.equal(merged.lines[2079].character, doc.characters[1].id);
  const split = splitCharacter(merged, doc.lines[0].id, "Different");
  assert.equal(split.characters.length, 21);
  assert.equal(split.characters.at(-1).voice, "");
  assert.equal(split.lines[2079].character, merged.lines[2079].character);
  assert.notEqual(split.lines[0].character, merged.lines[0].character);
  assert.equal(
    regenerate(doc, doc.characters[0].id).characters[0].generation,
    1,
  );
  assert.equal(regenerate(doc, null, doc.lines[0].id).lines[0].generation, 1);
  assert.equal(doc.lines[0].generation, 0);
});

import { divideCue } from "../../src/lib/movie.js";

test("a turn within one subtitle can be separated without guessing words or copying permission", () => {
  const doc = movieDocument(
    {
      lines: [
        {
          start: 1,
          end: 4,
          source: "First. Second.",
          speaker: "A",
          fromVideo: true,
          preset: "b".repeat(32),
        },
      ],
    },
    true,
  );
  const result = divideCue(doc, 0, 2.5);
  assert.equal(result.lines[0].source, doc.lines[0].source);
  assert.equal(result.lines[0].end, result.lines[1].start);
  assert.notEqual(result.lines[0].character, result.lines[1].character);
  assert.equal(result.lines[1].override, "");
  assert.equal(result.lines[1].fromVideo, false);
  assert.equal(result.lines[1].source, "");
});

import {
  applyDirection,
  castCharacter,
  correctLine,
  engineOf,
  openFindings,
  setDelivery,
} from "../../src/lib/movie.js";

const analysis = "c".repeat(32);
const detected = (speaker, group, more = {}) => ({
  speaker, analysis_id: analysis, group, start: 0, end: 1, source: "Line", text: "", ...more,
});

test("one detected voice belongs to the character with most of its lines", () => {
  const doc = movieDocument(
    { lines: [detected("Corrected", 1), detected("S1", 1), detected("S1", 1), detected("S2", 2)] },
    true,
  );
  const by = Object.fromEntries(doc.characters.map((c) => [c.name, c]));
  assert.equal(by.S1.group, 1);
  assert.equal(by.S2.group, 2);
  assert.equal(by.Corrected.analysis_id, undefined);
  const merged = recast(doc, by.S2.id, by.S1.id).characters.find((c) => c.name === "S1");
  assert.deepEqual(merged.links, [{ analysis_id: analysis, group: 2 }]);
});

test("a later analysis is linked to the character it recognised", () => {
  const doc = movieDocument({ lines: [detected("S1", 1)] }, true);
  const later = "d".repeat(32);
  const patch = editorPatch(doc, true, "p");
  const next = movieDocument(
    { ...patch, lines: [detected("S1", 1, { analysis_id: later, character_id: doc.characters[0].id })] },
    true,
  );
  assert.equal(next.characters.length, 1);
  assert.deepEqual(next.characters[0].links, [{ analysis_id: later, group: 1 }]);
});

test("a new character voice reaches its lines in both editors and keeps a line's own voice", () => {
  const preset = "e".repeat(32);
  const lines = [0, 1, 2].map((i) => ({ speaker: "A", start: i, end: i + 1, text: "ក", voice: i === 2 ? null : "Piseth", preset: i === 2 ? preset : null }));
  const doc = movieDocument({ lines }, true);
  const inTranslator = editorPatch(doc, false, "p");
  assert.deepEqual(inTranslator.segments.map((x) => x.cast), ["male", "male", preset]);
  const again = castCharacter(movieDocument(inTranslator, false), doc.characters[0].id, "female");
  assert.deepEqual(editorPatch(again, false, "p").segments.map((x) => x.cast), ["female", "female", preset]);
  assert.equal(engineOf(inTranslator.segments[2]), "voxcpm");
  assert.equal(engineOf(inTranslator.segments[0]), "edge");
});

test("delivery survives both editors", () => {
  const doc = movieDocument({ lines: [{ speaker: "A", start: 0, end: 1 }] }, true);
  const delivery = { emotion: "sad", intensity: 0.8, styles: ["crying"], pace: -10 };
  const next = editorPatch(setDelivery(doc, { [doc.lines[0].id]: delivery }), false, "p");
  assert.deepEqual(editorPatch(movieDocument(next, false), true, "p").lines[0].delivery, delivery);
});

test("drafts fill empty fields only", () => {
  const doc = movieDocument(
    { movie: { plot: "Mine", characters: [], glossary: {} }, lines: [{ speaker: "A", start: 0, end: 1, text: "ក" }, { speaker: "A", start: 1, end: 2, text: "" }] },
    true,
  );
  const [a, b] = doc.lines;
  const draft = applyDirection(doc, { task: "translate", texts: { [a.id]: "ខ", [b.id]: "គ" } });
  assert.equal(draft.count, 1);
  assert.deepEqual(draft.movie.lines.map((x) => x.text), ["ក", "គ"]);
  const story = applyDirection(doc, {
    task: "story", plot: "Other", genre: "drama", tone: "", scenes: { [doc.scenes[0].id]: "Arrival" }, characters: { [doc.characters[0].id]: { relationships: "older brother" } },
  });
  assert.equal(story.count, 3);
  assert.equal(story.movie.plot, "Mine");
  assert.equal(story.movie.characters[0].relationships, "older brother");
  assert.equal(applyDirection(story.movie, { task: "story", plot: "x", genre: "y", scenes: {}, characters: {} }).count, 0);
});

test("a review finding changes one line and disappears once the text is different", () => {
  const doc = movieDocument({ lines: [detected("S1", 1, { text: "ក" }), detected("S1", 1, { text: "ខ" })] }, true);
  const [a, b] = doc.lines;
  const result = { task: "review", issues: { [a.id]: { text: "ក", better: "គ", kind: "pronoun" }, [b.id]: { text: "old", better: "ឃ", kind: "name" } } };
  assert.equal(applyDirection(doc, result).count, 0);
  const found = openFindings(doc, result);
  assert.deepEqual(found.map((x) => x.id), [a.id]);
  const next = correctLine(doc, found[0]);
  assert.deepEqual(next.lines.map((x) => x.text), ["គ", "ខ"]);
  assert.deepEqual(openFindings(next, result), []);
});

test("new name spellings are added, saved ones stay", () => {
  const doc = { ...movieDocument({ lines: [detected("S1", 1)] }, true), glossary: { Emo: "ក" } };
  const next = applyDirection(doc, { task: "translate", texts: {}, glossary: { emo: "ខ", Proog: "គ" } });
  assert.deepEqual(next.movie.glossary, { Emo: "ក", Proog: "គ" });
  assert.equal(next.count, 1);
});

test("speaker proposals move only lines the owner has not decided meanwhile", () => {
  const movie = { characters: [{ id: "a" }, { id: "b" }, { id: "c" }], lines: [{ id: "1", character: "a" }, { id: "2", character: "c" }, { id: "3", character: "a" }, { id: "4", character: "b", review: true }] };
  const result = { task: "speakers", confirmed: ["4"], speakers: { 1: { from: "a", to: "b" }, 2: { from: "a", to: "b" }, 3: { from: "a", to: "gone" } } };
  const { count, movie: next } = applyDirection(movie, result);
  assert.equal(count, 2);
  assert.deepEqual(next.lines.map((x) => x.character), ["b", "c", "a", "b"]);
  assert.equal(next.lines[3].review, false);
});

test("a moved line is closed only when the voice says the same", () => {
  const movie = { characters: [{ id: "a" }, { id: "b" }], lines: [{ id: "1", character: "a", review: true }, { id: "2", character: "a", review: true }] };
  const to = { from: "a", to: "b" };
  const { movie: next } = applyDirection(movie, { task: "speakers", confirmed: [], sure: ["1"], speakers: { 1: to, 2: to } });
  assert.deepEqual(next.lines.map((x) => [x.character, x.review]), [["b", false], ["b", true]]);
});

test("a line whose speaker has no good support goes to the Review Center", () => {
  const movie = { characters: [{ id: "a" }], lines: [{ id: "1", character: "a", review: false }, { id: "2", character: "a", review: false }] };
  const { count, movie: next } = applyDirection(movie, { task: "speakers", confirmed: [], undecided: ["1", "2"], open: ["1"], speakers: {} });
  assert.equal(count, 1);
  assert.deepEqual(next.lines, [{ id: "1", character: "a", review: true }, { id: "2", character: "a", review: false }]);
});

test("a line loses its unchecked mark only when this very text was found good", () => {
  const movie = { characters: [], lines: [{ id: "1", text: "x", unchecked: "x" }, { id: "2", text: "y", unchecked: "y" }, { id: "3", text: "z", unchecked: "z" }] };
  const { count, movie: next } = applyDirection(movie, { task: "review", issues: { 3: {} }, clean: { 1: "x", 2: "older" } });
  assert.equal(count, 1);
  assert.deepEqual(next.lines.map((x) => x.unchecked), ["", "y", "z"]);
});

test("acting suggestions fill lines without an own delivery", () => {
  const own = { emotion: "sad", intensity: 0.5, styles: [], pace: 0 };
  const next = { emotion: "calm", intensity: 0.3, styles: [], pace: 0 };
  const movie = { lines: [{ id: "a", emotion: "happy" }, { id: "b", delivery: own }, { id: "c" }] };
  const { count, movie: done } = applyDirection(movie, { task: "act", deliveries: { a: next, b: next } });
  assert.equal(count, 1);
  assert.deepEqual(done.lines[0], { id: "a", emotion: "", delivery: next });
  assert.equal(done.lines[1].delivery, own);
});

test("a character's own readings are read line by line", () => {
  assert.deepEqual(readings("ក = ខ\n\nគ=\n = ឃ\nង = ច = ឆ\n ជ  =  ឈ "), { ក: "ខ", ជ: "ឈ" });
});
