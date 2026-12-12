# Diplomacy Protocol

Systems negotiate treaties. Services propose rate/trust agreements, sign
them, and live under them: break a treaty and a verifiable proof record
triggers sanctions — reputation loss and throttling, enforced collectively
by the victim's alliance. Reputation then decides who gets served first
when capacity is scarce, so trust has consequences and violations have a
price that escalates with repeat offences.

**Live demo:** https://geltraxgt.github.io/diplomacy-protocol/ — treaty map
with violations, sanctions and reputation in words, plus a treaty on/off
toggle on identical seeded load.

![Treaty map demo](docs/screenshots/demo.png)
![Treaties on, violations sanctioned](docs/screenshots/treaty-map.gif)
![Same seed, treaties off](docs/screenshots/demo-no-treaty.png)

> **Honest label:** simulation research example with simulated actors.
> Not a production governance system, not an IETF document. Numbers below
> describe this model under the stated parameters, not real services.

## How it works

- **Treaties** (`diplomacy/core.py`): pairwise rate agreements with a
  lifecycle — proposed → signed by both parties → active → expired or
  terminated. Only parties may sign or terminate; expiry is explicit,
  never silent.
- **Violation proofs**: exceeding an active treaty's rate in a tick
  produces a `ViolationProof` whose SHA-256 evidence hash covers treaty,
  violator, victim, tick and observed rate. Tampering with any field
  fails `verify()`. A proof is tamper-evident, not proof of truth — see
  `SPEC.md` on false claims.
- **Sanctions**: reputation drops per proven violation, and the violator's
  allowed rate toward the victim — and toward every alliance-mate of the
  victim, even without a direct treaty — is throttled at the gate.
  Repeat offences against the same victim double the sanction duration
  (capped at 8×), which is what makes the violation rate fall instead of
  re-offending on a fixed period. Clean ticks slowly restore reputation
  toward neutral: consequences, not permanent exile.
- **Reputation-priced serving**: receivers serve higher-reputation
  senders first up to capacity. Unserved requests drop and are counted.
- **Alliances**: collective enforcement groups; a violation against one
  member sanctions the violator with all of them.

Full protocol: [`SPEC.md`](SPEC.md) (RFC-style, explicitly not IETF) —
treaty format, lifecycle, proof format, sanctions, reputation dynamics,
and security considerations including false violation claims, Sybil
actors, colluding alliances, sanction griefing and reputation
whitewashing.

## Benchmark: treaties vs no treaties

Identical cast and seed; only treaties and the alliance differ. 12 actors,
capacity 30/tick each, treaty rate limit 5, 200 ticks, seed 42.
Reproduce: `./bin/diplomacy bench` (writes `bench/results.json`).

| selfish actors | treaty cooperation | baseline cooperation | treaty dropped | baseline dropped | violations (treaty) | violation rate 1st → 2nd half | throughput both |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0/12 | 1.000 | 0.263 | 60,000 | 178,990 | 0 | 0 → 0 /tick | 360.0 |
| 3/12 | 0.982 | 0.194 | 42,036 | 211,895 | 132 | 0.99 → 0.33 /tick | 360.0 |
| 6/12 | 0.956 | 0.098 | 24,091 | 264,708 | 264 | 1.98 → 0.66 /tick | 360.0 |

Honest reading:

- **Cooperation is the win.** Even with half the cast selfish, treaty
  worlds stay above 0.95 compliant traffic while the baseline collapses
  to 0.098 — without treaties there is no agreed limit to comply with and
  no consequence for flooding.
- **Sanctions bite over time.** The violation rate falls by two-thirds
  from the first half to the second at every selfish fraction; escalating
  sanction duration is the mechanism. Every violation carries a proof
  that verifies (132/132, 264/264).
- **Throughput does not move.** Delivered load is capacity-bound in both
  worlds (360/tick, 72,000 total). Treaties deliver the same useful work
  with up to ~11× fewer dropped requests — they remove waste and
  contention, they do not create capacity. Anyone claiming a throughput
  gain here would be fudging; the table says otherwise.
- Reputation separates the cast: mean 0.31 / min 0.11 at 50% selfish
  under treaties, flat 0.5 for everyone without them.

## Run it

```bash
git clone https://github.com/GeltraxGT/diplomacy-protocol.git
cd diplomacy-protocol
./bin/diplomacy demo     # one treaty-world run, summary
./bin/diplomacy sim      # metrics JSON (--no-treaties for baseline)
./bin/diplomacy bench    # treaty vs baseline, writes bench/results.json
python3 -m unittest discover -s tests
```

Exit codes: 0 success, 2 usage, 1 error. Python 3.10+, standard library
only.

## Honest limits

- Simulated actors with three hand-written strategies; real services
  strategise, collude and litigate in ways this model does not.
- Violation proofs are tamper-evident records, not proof the observation
  was honest; a lying victim is discussed in `SPEC.md`, not solved.
- No identity system: Sybil actors and reputation whitewashing (abandon a
  ruined name, return at neutral) are open problems, named in the spec.
- Alliance enforcement can become sanction griefing by a colluding bloc;
  the model has no court of appeal.
- Single-process simulation, no transport, no persistence, no auth.
- The demo is a labelled in-browser simulation mirroring the rules, not
  the Python core running in the page.

## Future work

Signed violation claims with observer quorums, stake-backed identity,
treaty renegotiation under changing load, sanction appeals, multi-hop
alliance treaties, second implementation against `SPEC.md`.

MIT licence. Crazy slate 4 — built side by side with its siblings, real
PRs and issues, honest benchmarks including the losses.
