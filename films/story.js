// Playing back a recorded transfer, and saying what happened in plain words.

export const PROBLEMS = [
  ["nothing", "Nothing", "Everything works."],
  ["reply", "A lost “got it”", "Picture 7 arrives, but the reply doesn’t make it back."],
  ["cut", "A bad cable", "The connection drops halfway through picture 7."],
  ["stop", "A sleepy computer", "The sending computer goes to sleep after picture 9."],
  ["flip", "A mirrored copy", "Someone flips picture 7 and sends it again with the same ID."],
  ["twin", "Two with one ID", "The scanner gives picture 8 the same ID as picture 7."],
];
export const RULES = [
  { name: "sender", ask: "If the sender doesn’t hear back, it should", options: [["give-up", "Give up on that one"], ["again", "Send it again"]] },
  { name: "twice", ask: "If an ID shows up twice, the hospital should", options: [["both", "Keep both"], ["newest", "Keep the newest"], ["first", "Keep the first"], ["compare", "Compare them"]] },
  { name: "check", ask: "At the end, somebody should", options: [["nobody", "Go home"], ["list", "Check all 12 IDs"]] },
];
export const key = (problem, rules) => [problem, rules.sender, rules.twice, rules.check].join("/");

const list = (n) => (n.length < 2 ? n.join("") : n.slice(0, -1).join(", ") + " and " + n.at(-1));

/** Walk through the steps. Each moment has the films hanging, the films set aside, and a sentence. */
export function play(problem, run) {
  let up = [],
    aside = [];
  const moments = [{ up, aside, say: "The scanner is about to send 12 pictures." }];
  run.steps.forEach((step, i) => {
    if (step.ask) {
      moments.push({ up, aside, say: step.missing.length ? `“Do you have all 12?” No: ${list(step.missing)} ${step.missing.length > 1 ? "are" : "is"} missing.` : "“Do you have all 12?” Every ID on the list is there." });
      return;
    }
    const n = step.send,
      twin = problem === "twin" && n === 8,
      film = { n, id: twin ? 7 : n, flipped: step.kind === "flipped" },
      start = twin ? "Picture 8 shows up with picture 7’s ID" : film.flipped ? "A mirrored picture 7 shows up" : step.kind === "again" ? `Picture ${n} is sent again` : `Picture ${n} arrives`;
    let end = ".";
    if (step.did === "never-arrived") return moments.push({ up, aside, say: `The cable cuts out halfway through picture ${n}.` });
    if (step.did === "saved") up = [...up, film];
    if (step.did === "saved-too") (up = [...up, film]), (end = twin ? ". Both are kept." : ". Now there are two.");
    if (step.did === "replaced") (end = twin ? ", so 7 is thrown out." : ", and takes the old one’s place."), (up = [...up.filter((f) => f.id !== film.id), film]);
    if (step.did === "ignored") end = twin ? ", so it’s thrown out." : ". There’s already a 7, so it’s ignored.";
    if (step.did === "same") end = ". It’s exactly the same, so it’s ignored.";
    if (step.did === "aside") (aside = [...aside, film]), (end = ". It isn’t the same picture, so it’s set aside for a person.");
    if (!step.heard) end = ", but the “got it” never makes it back.";
    moments.push({ up, aside, say: start + end });
    const next = run.steps[i + 1];
    if (problem === "stop" && n === 9 && step.kind === "picture") moments.push({ up, aside, say: next ? "The sending computer goes to sleep. It wakes up for the check." : "The sending computer goes to sleep. The last three never leave." });
  });
  return moments;
}

/** What's wrong with the films that ended up on the light box. */
export function wrong(run) {
  const count = (n, how) => run.kept.filter((f) => f[0] === n && f[1] === how).length,
    all = Array.from({ length: 12 }, (_, i) => i + 1);
  return { missing: all.filter((n) => !count(n, "right") && !count(n, "flipped")), extra: all.filter((n) => count(n, "right") > 1), mirrored: all.filter((n) => count(n, "flipped")) };
}

/** right, told (wrong, but a person knows) or hidden (wrong, and nobody knows) */
export const grade = (run) => (run.good ? "right" : run.told ? "told" : "hidden");
export const GRADES = { right: "All 12 right", told: "Wrong, and someone’s told", hidden: "Wrong, and nobody knows" };

export function verdict(run) {
  if (run.good) {
    if (run.aside.length) return "All 12 are right. The odd one out is waiting for a person to look at it.";
    return run.failed.length ? "All 12 are right, but the sender thinks picture 7 got lost." : "All 12 are right.";
  }
  const { missing, extra, mirrored } = wrong(run),
    parts = [];
  if (missing.length) parts.push(`${missing.length > 1 ? "Pictures" : "Picture"} ${list(missing)} ${missing.length > 1 ? "are" : "is"} missing`);
  if (extra.length) parts.push(`there are two of picture ${list(extra)}`);
  if (mirrored.length) parts.push(`picture ${list(mirrored)} ${extra.length || run.kept.length > 12 ? "is there twice, once mirrored" : "is mirrored"}`);
  const text = parts.join(", and ");
  return `${text[0].toUpperCase()}${text.slice(1)}. ${run.aside.length ? "It’s been set aside, and a person knows." : run.told ? "The sender knows it didn’t get through." : "Nobody knows."}`;
}
