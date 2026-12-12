"use strict";
/* Diplomacy Protocol demo — in-browser simulation, simulated actors.
   Mirrors the Python core's rules: treaty rate limits, proven violations,
   reputation + throttle sanctions (alliance-collective), reputation-first
   serving, slow reputation recovery. Vanilla JS, zero external resources. */

var SEED = 42;
var BASELINE_RATE = 6;      // compliant rate where no treaty applies
var RATE_LIMIT = 6;         // treaty max requests/tick each way
var SANCTION_TICKS = 20;
var THROTTLE = 0.25;        // allowed-rate multiplier while sanctioned
var REP_LOSS = 0.04;       // reputation lost per proven violation
var CAPACITY = 42;          // requests/tick each actor can serve
var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function mulberry32(seed) {
  var a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* Fixed cast: identical actors/strategies/seed in both modes. */
var CAST = [
  { id: "atlas",    name: "Atlas",    strategy: "cooperative",   alliance: "North Alliance", x: 150, y: 110 },
  { id: "borealis", name: "Borealis", strategy: "cooperative",   alliance: "North Alliance", x: 255, y: 80 },
  { id: "cinder",   name: "Cinder",   strategy: "selfish",       alliance: "North Alliance", x: 200, y: 195 },
  { id: "delta",    name: "Delta",    strategy: "cooperative",   alliance: "South Alliance", x: 472, y: 330 },
  { id: "ember",    name: "Ember",    strategy: "opportunistic", alliance: "South Alliance", x: 598, y: 298 },
  { id: "flint",    name: "Flint",    strategy: "selfish",       alliance: "South Alliance", x: 530, y: 425 },
  { id: "grove",    name: "Grove",    strategy: "cooperative",   alliance: null, x: 360, y: 140 },
  { id: "harbor",   name: "Harbor",   strategy: "opportunistic", alliance: null, x: 375, y: 300 },
  { id: "ion",      name: "Ion",      strategy: "selfish",       alliance: null, x: 120, y: 400 },
  { id: "juniper",  name: "Juniper",  strategy: "cooperative",   alliance: null, x: 620, y: 120 }
];
var TREATY_PAIRS = [
  ["atlas","borealis"],["atlas","cinder"],["borealis","cinder"],
  ["delta","ember"],["delta","flint"],["ember","flint"],
  ["atlas","grove"],["borealis","juniper"],["cinder","harbor"],
  ["delta","harbor"],["ember","juniper"],["flint","ion"],
  ["grove","harbor"],["grove","juniper"],["harbor","ion"],["ion","atlas"],
  ["grove","delta"],["harbor","ember"]
];
var ALLIANCES = [
  { name: "North Alliance", x: 62, y: 28, w: 282, h: 228 },
  { name: "South Alliance", x: 408, y: 248, w: 262, h: 240 }
];

var state = null;
var timer = null;
var selectedId = null;

function treatyKey(a, b) { return a < b ? a + "|" + b : b + "|" + a; }

function freshState(treatiesOn) {
  var actors = {};
  CAST.forEach(function (c) {
    actors[c.id] = {
      id: c.id, name: c.name, strategy: c.strategy, alliance: c.alliance,
      x: c.x, y: c.y, reputation: 0.5, sanctionedUntil: {}, violatedThisTick: false
    };
  });
  return {
    treatiesOn: treatiesOn, tick: 0, rng: mulberry32(SEED), actors: actors,
    sent: 0, compliant: 0, delivered: 0, dropped: 0,
    violations: 0, sanctions: 0, sanctionedDropped: 0,
    violatingEdges: {}, lastViolators: {}
  };
}

function repWord(rep) {
  if (rep >= 0.65) return "trusted";
  if (rep >= 0.45) return "steady";
  if (rep >= 0.25) return "watched";
  return "distrusted";
}
function isSanctioned(actor, towardId) {
  return (actor.sanctionedUntil[towardId] || -1) >= state.tick;
}
function sanctionTicksLeft(actor) {
  var left = 0;
  Object.keys(actor.sanctionedUntil).forEach(function (k) {
    left = Math.max(left, actor.sanctionedUntil[k] - state.tick + 1);
  });
  return left;
}
function desiredRate(sender, hasTreaty) {
  var jitter = Math.floor(state.rng() * 3) - 1; // seeded: identical load both modes
  if (sender.strategy === "cooperative") return Math.max(1, 5 + jitter);
  if (sender.strategy === "selfish") return 14 + jitter;
  /* opportunistic: complies under a treaty while reputation holds */
  if (hasTreaty && sender.reputation >= 0.35) return Math.max(1, 5 + jitter);
  return 12 + jitter;
}

function step() {
  state.tick += 1;
  state.violatingEdges = {};
  state.lastViolators = {};
  var ids = CAST.map(function (c) { return c.id; });
  ids.forEach(function (id) { state.actors[id].violatedThisTick = false; });
  var incoming = {}; ids.forEach(function (id) { incoming[id] = []; });
  var tickViolations = [];

  ids.forEach(function (sid) {
    var sender = state.actors[sid];
    ids.forEach(function (rid) {
      if (sid === rid) return;
      var receiver = state.actors[rid];
      var hasTreaty = state.treatiesOn &&
        TREATY_PAIRS.some(function (p) { return treatyKey(p[0], p[1]) === treatyKey(sid, rid); });
      var want = desiredRate(sender, hasTreaty);
      var attempted = want;

      if (state.treatiesOn && isSanctioned(sender, rid)) {
        /* Gate: allowed rate throttled; excess dropped, counted, and the
           sanctioned sender complies at the throttled rate (deterrence). */
        var allowed = Math.max(1, Math.floor(RATE_LIMIT * THROTTLE));
        if (attempted > allowed) {
          state.sanctionedDropped += attempted - allowed;
          state.dropped += attempted - allowed;
          attempted = allowed;
        }
      } else if (hasTreaty && attempted > RATE_LIMIT) {
        /* Proven violation -> proof record + immediate sanction, enforced
           collectively by the victim's whole alliance. */
        state.violations += 1;
        state.sanctions += 1;
        sender.violatedThisTick = true;
        state.lastViolators[sid] = true;
        state.violatingEdges[treatyKey(sid, rid)] = true;
        sender.reputation = Math.max(0, sender.reputation - REP_LOSS);
        var enforcers = [rid];
        if (receiver.alliance) {
          ids.forEach(function (mid) {
            if (mid !== rid && state.actors[mid].alliance === receiver.alliance) enforcers.push(mid);
          });
        }
        enforcers.forEach(function (mid) {
          sender.sanctionedUntil[mid] = state.tick + SANCTION_TICKS - 1;
        });
        tickViolations.push(sender.name + " → " + receiver.name +
          " sent " + attempted + " over treaty limit " + RATE_LIMIT +
          " (proof recorded; sanctioned by " +
          (receiver.alliance ? receiver.alliance : receiver.name) + ")");
      }

      /* Counters use pre-gate attempted load, so sent is the identical
         seeded load in both modes and delivered + dropped = sent. */
      var limit = hasTreaty ? RATE_LIMIT : BASELINE_RATE;
      state.sent += want;
      if (want <= limit) state.compliant += want;
      incoming[rid].push({ from: sid, rate: attempted, rep: sender.reputation });
    });
  });

  /* Serving: capacity-bound, higher reputation served first. */
  ids.forEach(function (rid) {
    var queue = incoming[rid].slice().sort(function (a, b) { return b.rep - a.rep; });
    var room = CAPACITY;
    queue.forEach(function (req) {
      var served = Math.min(room, req.rate);
      state.delivered += served;
      state.dropped += req.rate - served;
      room -= served;
    });
  });

  /* Reputation recovery: quiet ticks drift back toward 0.5. */
  ids.forEach(function (id) {
    var a = state.actors[id];
    if (!a.violatedThisTick && a.reputation !== 0.5) {
      a.reputation += Math.sign(0.5 - a.reputation) *
        Math.min(0.002, Math.abs(0.5 - a.reputation));
    }
  });

  if (tickViolations.length) {
    log("Tick " + state.tick + ": " + tickViolations.length + " violation(s) — " +
        tickViolations.slice(0, 3).join("; ") +
        (tickViolations.length > 3 ? "; …" : ""));
  } else if (state.tick % 10 === 0) {
    log("Tick " + state.tick + ": no violations; cooperation " +
        cooperationPct() + ", delivered " + state.delivered + ".");
  }
  render();
}

function cooperationPct() {
  return state.sent ? Math.round(1000 * state.compliant / state.sent) / 10 + "%" : "—";
}

/* ---------- rendering ---------- */
var svgNS = "http://www.w3.org/2000/svg";
function el(tag, attrs, text) {
  var n = document.createElementNS(svgNS, tag);
  Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
  if (text) n.textContent = text;
  return n;
}
var edgeEls = {}, badgeEls = {}, nodeEls = {}, subEls = {};

function buildMap() {
  var svg = document.getElementById("map");
  ALLIANCES.forEach(function (al) {
    svg.appendChild(el("rect", { "class": "alliance-hull", x: al.x, y: al.y,
      width: al.w, height: al.h, rx: 26 }));
    svg.appendChild(el("text", { "class": "alliance-label", x: al.x + 14, y: al.y + 24 },
      al.name + " (collective enforcement)"));
  });
  TREATY_PAIRS.forEach(function (p) {
    var a = state.actors[p[0]], b = state.actors[p[1]];
    var line = el("line", { "class": "treaty-edge", x1: a.x, y1: a.y, x2: b.x, y2: b.y });
    svg.appendChild(line);
    edgeEls[treatyKey(p[0], p[1])] = line;
    var badge = el("text", { "class": "violation-badge",
      x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - 6, "text-anchor": "middle" }, "⚠ violation");
    badge.style.display = "none";
    svg.appendChild(badge);
    badgeEls[treatyKey(p[0], p[1])] = badge;
  });
  CAST.forEach(function (c) {
    var g = el("g", { "class": "node " + c.strategy, tabindex: "0", role: "button",
      "aria-label": c.name + ", " + c.strategy + " actor" });
    g.appendChild(el("circle", { cx: c.x, cy: c.y, r: 17 }));
    g.appendChild(el("text", { "class": "node-name", x: c.x, y: c.y + 36 }, c.name));
    var sub = el("text", { "class": "node-sub", x: c.x, y: c.y + 51 }, "");
    g.appendChild(sub);
    subEls[c.id] = sub;
    g.addEventListener("click", function () { selectActor(c.id); });
    g.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); selectActor(c.id); }
    });
    svg.appendChild(g);
    nodeEls[c.id] = g;
  });
}

function actorStatusWords(a) {
  var left = sanctionTicksLeft(a);
  var s = a.strategy + " · reputation " + a.reputation.toFixed(2) +
    " (" + repWord(a.reputation) + ")" +
    (a.alliance ? " · " + a.alliance : " · no alliance");
  if (state.treatiesOn && left > 0) {
    s += " · SANCTIONED: throttled to " + Math.round(THROTTLE * 100) +
      "% allowed rate for " + left + " more tick(s)";
  }
  return s;
}

function selectActor(id) {
  selectedId = id;
  renderDetail();
}
function renderDetail() {
  if (!selectedId) return;
  var a = state.actors[selectedId];
  document.getElementById("actor-detail").textContent =
    a.name + " — " + actorStatusWords(a) + ".";
}

function render() {
  document.getElementById("tick-count").textContent = state.tick;
  document.getElementById("count-cooperation").textContent = cooperationPct();
  document.getElementById("count-delivered").textContent = state.delivered;
  document.getElementById("count-violations").textContent = state.violations;
  document.getElementById("count-sanctions").textContent = state.sanctions;
  document.getElementById("count-dropped").textContent = state.dropped;
  document.getElementById("toggle-state").textContent = state.treatiesOn ? "ON" : "OFF";

  Object.keys(edgeEls).forEach(function (k) {
    var violating = !!state.violatingEdges[k];
    edgeEls[k].setAttribute("class", "treaty-edge" +
      (!state.treatiesOn ? " off" : "") + (violating ? " violating" : "") +
      (violating && !reducedMotion ? " flash" : ""));
    badgeEls[k].style.display = violating ? "" : "none";
    if (violating && !reducedMotion) badgeEls[k].setAttribute("class", "violation-badge flash");
    else badgeEls[k].setAttribute("class", "violation-badge");
  });

  var list = document.getElementById("actor-list");
  list.innerHTML = "";
  CAST.forEach(function (c) {
    var a = state.actors[c.id];
    var left = sanctionTicksLeft(a);
    nodeEls[c.id].setAttribute("class", "node " + c.strategy +
      (state.treatiesOn && left > 0 ? " sanctioned" : ""));
    nodeEls[c.id].setAttribute("aria-label", a.name + ", " + actorStatusWords(a));
    subEls[c.id].textContent = c.strategy + " · " + repWord(a.reputation) +
      " " + a.reputation.toFixed(2) +
      (state.treatiesOn && left > 0 ? " · sanctioned" : "");
    var li = document.createElement("li");
    var who = document.createElement("span"); who.className = "who"; who.textContent = a.name + " ";
    var status = document.createElement("span"); status.className = "status";
    status.textContent = actorStatusWords(a);
    if (state.treatiesOn && left > 0) status.className += " sanction-word";
    li.appendChild(who); li.appendChild(status);
    list.appendChild(li);
  });
  renderDetail();
}

function log(msg) {
  var ol = document.getElementById("log");
  var li = document.createElement("li");
  li.textContent = msg;
  ol.appendChild(li);
  while (ol.children.length > 30) ol.removeChild(ol.firstChild);
  ol.scrollTop = ol.scrollHeight;
}

/* ---------- controls ---------- */
function setPlaying(play) {
  var btn = document.getElementById("btn-play");
  if (play && !timer) {
    timer = setInterval(step, reducedMotion ? 1400 : 700);
    btn.textContent = "⏸ Pause"; btn.setAttribute("aria-pressed", "true");
  } else if (!play && timer) {
    clearInterval(timer); timer = null;
    btn.textContent = "▶ Play"; btn.setAttribute("aria-pressed", "false");
  }
}
function reset(treatiesOn, why) {
  setPlaying(false);
  state = freshState(treatiesOn);
  document.getElementById("log").innerHTML = "";
  log(why + " Identical seeded load (seed " + SEED + ", same " + CAST.length +
      " simulated actors); treaties " + (treatiesOn ? "ON — sanctions armed." :
      "OFF — no-treaty baseline, selfish actors flood freely."));
  render();
}

document.getElementById("btn-play").addEventListener("click", function () { setPlaying(!timer); });
document.getElementById("btn-step").addEventListener("click", function () { setPlaying(false); step(); });
document.getElementById("btn-reset").addEventListener("click", function () {
  reset(state.treatiesOn, "Reset.");
});
document.getElementById("toggle-treaties").addEventListener("change", function (ev) {
  reset(ev.target.checked, "Treaties toggled " + (ev.target.checked ? "on." : "off."));
});
document.addEventListener("keydown", function (ev) {
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  var tag = (ev.target && ev.target.tagName) || "";
  if (tag === "INPUT" || tag === "TEXTAREA") return;
  var k = ev.key.toLowerCase();
  if (k === "p") { setPlaying(!timer); }
  else if (k === "s") { setPlaying(false); step(); }
  else if (k === "r") { reset(state.treatiesOn, "Reset."); }
  else if (k === "t") {
    var t = document.getElementById("toggle-treaties");
    t.checked = !t.checked;
    reset(t.checked, "Treaties toggled " + (t.checked ? "on." : "off."));
  }
});

/* Loading state first, then reveal the seeded map. */
state = freshState(true);
buildMap();
render();
log("Seeded world ready (seed " + SEED + "). Press Play, or Step one tick at a time.");
window.requestAnimationFrame(function () {
  setTimeout(function () {
    document.getElementById("loading").hidden = true;
  }, 350);
});

/* Small handle for automated verification. */
window.__diplomacyDemo = {
  step: step,
  reset: reset,
  snapshot: function () {
    return { tick: state.tick, treatiesOn: state.treatiesOn, sent: state.sent,
      compliant: state.compliant, delivered: state.delivered, dropped: state.dropped,
      violations: state.violations, sanctions: state.sanctions };
  }
};
