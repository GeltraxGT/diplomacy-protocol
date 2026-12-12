# Diplomacy Protocol — binding contract

Crazy slate 4. GeltraxGT only. Python standard library only. MIT.
Simulation research example: simulated actors, not a production governance
system, not an IETF document. Label that honestly everywhere.

## Idea

Services negotiate treaties: rate/trust agreements between pairs (and
alliances). Violations produce verifiable proof records, trigger sanctions
(reputation loss, throttling, exclusion), and reputation consequences feed
back into who gets trusted with traffic. The question the benchmark answers:
do treaties + sanctions raise cooperation and useful throughput versus a
no-treaty baseline when some actors are selfish?

## Core model (Slice A owns `diplomacy/` + `tests/test_core.py`)

Package `diplomacy/` with `__init__.py` re-exporting the public names.

- `Actor`: dataclass — `actor_id: str`, `strategy: str` one of
  `"cooperative" | "selfish" | "opportunistic"`, `capacity: int`
  (requests/tick it can serve), `reputation: float` in [0, 1], default 0.5.
  Invalid strategy / capacity < 1 / reputation outside [0, 1] raise
  `ValueError`.
- `Treaty`: dataclass — `treaty_id: str`, `parties: tuple[str, str]`
  (exactly two distinct parties), `rate_limit: int` (>= 1, max requests per
  tick each party may send the other), `duration: int` (>= 1 ticks),
  `sanction_reputation: float` in (0, 1] (reputation lost per proven
  violation), `throttle_factor: float` in (0, 1) (multiplier applied to a
  violator's allowed rate while sanctioned), `created_tick: int`,
  `signatures: set[str]`, `status: str` one of
  `"proposed" | "active" | "expired" | "terminated"`.
  - `sign(actor_id)`: only a party may sign; signing twice is a no-op;
    when both parties have signed a proposed treaty it becomes `active`.
  - `is_active(tick)`: active and `created_tick <= tick < created_tick +
    duration`. An active treaty past its duration reports expired via
    `refresh(tick)` (status -> `"expired"`), never silently stays active.
  - `terminate(actor_id)`: a party may terminate an active/proposed treaty;
    non-parties raise `ValueError`.
  - `other_party(actor_id)`: returns the counterpart or raises `ValueError`.
- `ViolationProof`: dataclass — `treaty_id`, `violator`, `victim`, `tick`,
  `observed_rate`, `rate_limit`, `evidence_hash: str`. Hash is
  `sha256` over the canonical field string; `verify()` recomputes and
  returns bool. Tampering with any field fails verification.
- `Alliance`: dataclass — `alliance_id: str`, `members: set[str]`.
  Collective enforcement: a proven violation against one member sanctions
  the violator with every member (see World).
- `World`: the simulation.
  - `World(actors: list[Actor], treaties: list[Treaty] = (), alliances:
    list[Alliance] = (), seed: int = 42)`. Duplicate actor ids raise.
  - `run(ticks: int) -> dict` metrics (below). Deterministic given seed.
  - Per tick, each actor sends requests to each other actor. Desired rate
    is strategy-driven: cooperative sends at most the treaty rate limit
    (or a modest baseline rate with no treaty); selfish sends well above
    any limit; opportunistic complies while its reputation is high and
    defects when reputation is already low or no treaty covers the pair.
    Exact rates are Slice A's choice but must be documented in code and
    produce the qualitative ordering in the benchmark.
  - Serving: a receiver serves up to `capacity` requests/tick total,
    preferring senders with higher reputation (trust has consequences).
    Unserved requests are dropped, counted, never silently delivered.
  - Violation detection: if an active treaty covers a pair and the sender
    exceeds `rate_limit` in a tick, record a `ViolationProof` and apply
    sanctions immediately: violator reputation -= `sanction_reputation`
    (floored at 0), and for `sanction_ticks` (default 20) the violator's
    allowed rate toward the victim — and toward every alliance-mate of the
    victim — is multiplied by `throttle_factor`. Sanctioned excess is
    dropped at the gate, counted as `sanctioned_dropped`.
  - Reputation recovery: a tick with no violations by an actor slowly
    restores reputation toward 0.5 (documented rate), so sanctions are
    consequences, not permanent exile, unless violations repeat.
  - Metrics dict keys (exact): `ticks`, `actors`, `treaties_active`,
    `requests_sent`, `requests_delivered`, `requests_dropped`,
    `cooperation_rate` (compliant sent / total sent; compliant = within
    treaty limit where a treaty applies, or within baseline rate where
    none does), `throughput` (delivered / ticks), `violations`,
    `sanctions_applied`, `sanctioned_dropped`,
    `violation_rate_first_half`, `violation_rate_second_half`
    (violations per tick in each half — sanction effectiveness shows as a
    fall), `mean_reputation`, `min_reputation`, `proofs_verified`
    (count of proofs whose `verify()` passes; must equal `violations`).
- `make_world(scenario: str = "mixed", seed: int = 42, treaties: bool =
  True) -> World`: builds a documented default cast (at least 8 actors,
  mix of strategies, at least one alliance when treaties on). With
  `treaties=False` the identical cast runs with no treaties/alliances —
  this is the benchmark baseline, same seed, same actors.

## Slice B owns `SPEC.md`, `bench/`, `bin/diplomacy`, `tests/test_bench_cli.py`

- `SPEC.md`: RFC-style (explicitly not IETF) — treaty format field table,
  lifecycle (propose/sign/active/expire/terminate), violation proof format
  and verification, sanctions (reputation, throttle, alliance collective
  enforcement), reputation dynamics, security considerations (false
  violation claims, Sybil actors, colluding alliances, sanction griefing,
  reputation whitewashing), honest limits.
- `bench/benchmark.py`: runs treaty vs no-treaty baseline on identical
  cast/seed across selfish fractions (e.g. 0.0 / 0.25 / 0.5) and writes
  `bench/results.json` with real numbers from the merged core. If the core
  is not importable it must exit 2 and write nothing — never fabricate.
- `bin/diplomacy`: CLI `demo|bench|sim`, exit codes 0 / 2 usage / 1 error.
  `demo` prints a short treaty-world summary; `bench` runs the benchmark;
  `sim` prints metrics JSON for one run. Executable bit matters (mode
  100755 in the remote tree; API-push replay can drop it — check).
- Tests must skip cleanly (not fail) when the core is absent on the branch.

## Slice C owns `web/`, `index.html`, `tests/test_demo.py`

- Self-contained treaty-map demo: actors as nodes, treaties as edges,
  violations flashing, sanctions/reputation shown in words (not colour
  alone), alliance grouping visible, treaty on/off toggle on identical
  seeded load, counters (cooperation, delivered, violations, sanctions).
- Honest label: in-browser simulation mirroring the rules, simulated
  actors. Loading state first, keyboard support, reduced-motion,
  zero external resources.
- `index.html` at repo root redirects/serves the demo for GitHub Pages.
- `tests/test_demo.py`: static checks (files exist, label present, no
  external URLs, key controls present).

## Integration (coordinator)

Merge PRs only after green CI (Python 3.10 + 3.12). Regenerate
`bench/results.json` against the merged core, real screenshots/GIF in
`docs/screenshots/`, full README with benchmark table + honest reading,
favicon, exec-bit check, fresh-clone test run, Pages 200 verification.

## Rules for every slice

- Real PRs/issues only; no backdating, no farming.
- Never read/print/commit credentials. Push via
  `~/workspace/ci-healer-tools/api_push.py` (plain git push never works
  for GeltraxGT). Identity: GeltraxGT
  <88043201+GeltraxGT@users.noreply.github.com>.
- Do not touch Geltrax69. Do not edit another slice's files.
