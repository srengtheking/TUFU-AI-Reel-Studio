import assert from "node:assert/strict";
import test from "node:test";
import { conflicts, edit, FILTERS, toSrt, withTexts } from "../../src/lib/script.js";

const line = { id: "a", text: "សួស្តី", character: "x", start: 620.5, end: 622, class: "passed", flags: [], decision: "" };
const other = { ...line, id: "b", text: "ទៅណា", start: 623, end: 624.25 };

test("an edit that returns to the saved words is no edit", () => {
  const once = edit({}, line, { text: "ជំរាបសួរ" });
  assert.equal(once.a.text, "ជំរាបសួរ");
  assert.deepEqual(edit(once, line, { text: "សួស្តី" }), {});
  const both = edit(once, line, { character: "y" });
  assert.deepEqual([both.a.text, both.a.character], ["ជំរាបសួរ", "y"]);
  assert.ok(FILTERS.edited(line, both) && !FILTERS.edited(other, both));
});

test("only the edited line changes, and newer words of somebody else are not overwritten", () => {
  const movie = { revision: 4, lines: [line, other] };
  const edits = edit({}, line, { text: " ជំរាបសួរ " });
  assert.deepEqual(conflicts(movie, edits), []);
  const next = withTexts(movie, edits);
  assert.deepEqual([next.lines[0].text, next.lines[1], next.revision], ["ជំរាបសួរ", other, 4]);
  assert.deepEqual(conflicts({ lines: [{ ...line, text: "ថ្មី" }, other] }, edits), ["a"]);
  assert.deepEqual(conflicts({ lines: [other] }, edits), ["a"]);
});

test("the subtitles count from the beginning of the episode", () => {
  assert.equal(toSrt([line, { ...line, text: " " }, other], 618.64), "1\n00:00:01,860 --> 00:00:03,360\nសួស្តី\n\n2\n00:00:04,360 --> 00:00:05,610\nទៅណា\n");
});
