import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { PROBLEMS, RULES, grade, key, play, verdict, wrong } from "./story.js";

const runs = JSON.parse(readFileSync(new URL("./recorded.json", import.meta.url), "utf8"));
const every = [];
for (const [problem] of PROBLEMS)
  for (const [sender] of RULES[0].options) for (const [twice] of RULES[1].options) for (const [check] of RULES[2].options) every.push([problem, { sender, twice, check }]);
const same = (films) => films.map((f) => [f.n, f.flipped ? "flipped" : "right"]).sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1]));

test("there's a recording for every mix, and no spares", () => {
  assert.deepEqual(every.map(([p, r]) => key(p, r)).sort(), Object.keys(runs).sort());
});

test("playing a recording back ends with exactly the files that were on disk", () => {
  for (const [problem, rules] of every) {
    const run = runs[key(problem, rules)],
      last = play(problem, run).at(-1);
    assert.deepEqual(same(last.up), run.kept, key(problem, rules));
    assert.deepEqual(same(last.aside), run.aside, key(problem, rules));
  }
});

test("the grade matches what's really wrong", () => {
  for (const [problem, rules] of every) {
    const run = runs[key(problem, rules)],
      w = wrong(run),
      clean = !w.missing.length && !w.extra.length && !w.mirrored.length;
    assert.equal(grade(run) === "right", clean);
    assert.equal(/^All 12/.test(verdict(run)), clean);
  }
});

test("what the page says about the best rules is true", () => {
  const sets = {};
  for (const [problem, rules] of every) (sets[key("", rules)] ??= []).push(grade(runs[key(problem, rules)]));
  const open = Object.entries(sets).filter(([, g]) => !g.includes("hidden"));
  assert.deepEqual(open.map(([k]) => k).sort(), ["/again/compare/list", "/give-up/compare/list"]);
  const right = (g) => g.filter((x) => x === "right").length;
  assert.equal(right(sets["/again/compare/list"]), 5);
  assert.equal(Math.max(...Object.values(sets).map(right)), 5);
});

test("the list check never notices a mirrored picture", () => {
  for (const [sender] of RULES[0].options) for (const [twice] of RULES[1].options) assert.deepEqual(runs[key("flip", { sender, twice, check: "list" })].steps.find((s) => s.ask).missing, []);
});
