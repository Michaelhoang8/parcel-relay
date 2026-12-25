const $ = (id) => document.getElementById(id),
  still = () => matchMedia("(prefers-reduced-motion:reduce)").matches;
let problem = "reply",
  rules = { sender: "again", twice: "both", check: "nobody" },
  moments,
  at = 0,
  timer;
const now = () => RUNS[key(problem, rules)];
const MARK = {
  right: '<svg viewBox="0 0 26 26" aria-hidden="true"><circle cx="13" cy="13" r="13" fill="#14713f"/><path d="M7 13.5l4 4 8-9" fill="none" stroke="#fff" stroke-width="3"/></svg>',
  told: '<svg viewBox="0 0 26 26" aria-hidden="true"><path d="M13 1l12.500 23H.5z" fill="#d97a1a"/><path d="M13 9v7M13 18.500v3" stroke="#fff" stroke-width="3"/></svg>',
  hidden: '<svg viewBox="0 0 26 26" aria-hidden="true"><circle cx="13" cy="13" r="13" fill="#c92f1f"/><path d="M8 8l10 10M18 8L8 18" stroke="#fff" stroke-width="3"/></svg>',
};
const picture = (f, extra = "") => `<button class="film ${f.flipped ? "flipped" : ""} ${extra}" data-n="${f.n}" data-f="${f.flipped ? 1 : ""}" aria-label="Look closer at picture ${f.n}"><img alt="" src="data:image/webp;base64,${FILMS[f.n - 1]}"><i>${f.n}</i>`;

function draw(newest = false) {
  const m = moments[at],
    end = at === moments.length - 1,
    run = now(),
    bad = wrong(run),
    before = at ? moments[at - 1].up : [];
  $("light").innerHTML = Array.from({ length: 12 }, (_, i) => {
    const n = i + 1,
      here = m.up.filter((f) => f.n === n);
    return `<div class="slot ${end && bad.missing.includes(n) ? "gone" : ""}">${n}${here.map((f, j) => {
      const tape = !end ? "" : f.flipped ? "mirrored" : here.length > 1 && j ? "extra copy" : "";
      return picture(f, (j ? "second " : "") + (newest && !before.includes(f) ? "new" : "")) + (tape ? `<span class="tape">${tape}</span>` : "") + "</button>";
    }).join("")}</div>`;
  }).join("");
  $("tray").hidden = !m.aside.length;
  $("tray").innerHTML = m.aside.map((f) => `<div class="slot">${picture(f)}</button></div>`).join("") + "<p><b>Set aside.</b> A person needs to look at this one.</p>";
  $("say").textContent = end ? verdict(run) : m.say;
  $("say").className = end ? grade(run) : "";
  for (const b of document.querySelectorAll(".film"))
    b.onclick = () => {
      $("bigfilm").src = "data:image/webp;base64," + FILMS[b.dataset.n - 1];
      $("bigfilm").className = b.dataset.f ? "flipped" : "";
      $("bigfilm").alt = `Picture ${b.dataset.n}: gel tubes seen end on`;
      $("bright").value = 100;
      $("bigfilm").style.filter = "";
      $("big").showModal();
    };
}
function start(fast = false) {
  clearTimeout(timer);
  moments = play(problem, now());
  moments.push({ ...moments.at(-1), say: "" });
  at = fast || still() ? moments.length - 1 : 0;
  draw();
  const plain = (m) => /^Picture \d+ arrives\.$/.test(m.say);
  const next = () => {
    if (at >= moments.length - 1) return;
    at++;
    draw(true);
    timer = setTimeout(next, plain(moments[at]) ? 210 : 2300);
  };
  if (at === 0) timer = setTimeout(next, 700);
}
function panel() {
  $("left").innerHTML =
    `<div class="ask"><h2>What goes wrong?</h2><div class="pick">${PROBLEMS.map(([id, name]) => `<button data-p="${id}" aria-pressed="${id === problem}">${name}</button>`).join("")}</div><p>${PROBLEMS.find((p) => p[0] === problem)[2]}</p></div>` +
    `<h2>Set the rules</h2>` +
    RULES.map((r) => `<div class="ask"><b>${r.ask}</b><div class="pick">${r.options.map(([id, name]) => `<button data-r="${r.name}" data-o="${id}" aria-pressed="${rules[r.name] === id}">${name}</button>`).join("")}</div></div>`).join("");
  for (const b of $("left").querySelectorAll("button"))
    b.onclick = () => {
      if (b.dataset.p) problem = b.dataset.p;
      else rules = { ...rules, [b.dataset.r]: b.dataset.o };
      all();
      $("left").querySelector(b.dataset.p ? `[data-p="${problem}"]` : `[data-r="${b.dataset.r}"][data-o="${b.dataset.o}"]`).focus({ preventScroll: true });
    };
  const got = PROBLEMS.map(([id]) => grade(RUNS[key(id, rules)])),
    count = (g) => got.filter((x) => x === g).length;
  $("score").innerHTML = PROBLEMS.map(([id, name], i) => `<li><button data-p="${id}" class="${got[i]}" aria-current="${id === problem}"><b>${name}</b><span>${MARK[got[i]]}${GRADES[got[i]]}</span></button></li>`).join("");
  for (const b of $("score").querySelectorAll("button")) b.onclick = () => ((problem = b.dataset.p), all(), $("light").scrollIntoView({ block: "center", behavior: still() ? "auto" : "smooth" }));
  $("sum").textContent = count("hidden")
    ? `${count("hidden") === 1 ? "One of these problems" : `${count("hidden")} of these problems`} can hide from you.`
    : count("right") === 5
      ? "Nothing can hide, and only one problem needs a person. No other rules do better."
      : "Nothing can hide from you now. Can you leave less for a person to fix?";
}
function all(fast) {
  panel();
  start(fast);
}
$("again").onclick = () => start();
$("bright").oninput = () => ($("bigfilm").style.filter = `brightness(${$("bright").value}%)`);
$("shut").onclick = () => $("big").close();
all();
