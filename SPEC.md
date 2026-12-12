# Diplomacy Protocol — Specification

```
Status:       Experimental simulation specification
Version:      0.1
Audience:     Implementers and readers of this repository
```

> **This is not an IETF document.** It is not an RFC, has not been
> reviewed by the IETF, and claims no standards status. It borrows the
> *style* of RFCs (numbered sections, normative keywords) because that
> style is precise, nothing more.
>
> **Scope label, stated plainly:** this is a simulation research
> example with simulated actors. It is not a production governance
> system, not a network protocol deployed between real services, and
> not evidence about how real organisations behave. Numbers produced
> by the benchmark describe this model under its stated assumptions.

The key words **MUST**, **MUST NOT**, **SHOULD**, and **MAY** in this
document are to be interpreted as described in RFC 2119 / RFC 8174
when, and only when, they appear in all capitals. (Citing those
documents does not make this one an IETF publication.)

## 1. Introduction

Services that call each other have a recurring problem: each pair
would be better off if both kept their request rates within agreed
bounds, but any single sender can gain by flooding a receiver, and
the receiver pays in dropped work for everyone else. Rate limiting
alone is unilateral and silent; it does not create an agreement, a
record of breach, or consequences that follow the breacher to other
relationships.

The Diplomacy Protocol models the missing layer as diplomacy:

1. Pairs of actors negotiate **treaties**: explicit rate agreements
   with a duration and pre-agreed sanctions.
2. A breach produces a **violation proof**: a small, tamper-evident
   record of what was observed.
3. Proven violations trigger **sanctions**: reputation loss and
   throttling, enforced **collectively** by the victim's alliance.
4. **Reputation** feeds back into service: receivers prefer senders
   with higher reputation when capacity is scarce, so trust has
   material consequences, and quiet behaviour slowly restores it.

The research question is narrow and testable: *do treaties plus
sanctions raise cooperation and useful throughput versus a no-treaty
baseline, on an identical cast with an identical seed, when some
actors are selfish?* `bench/benchmark.py` answers it for this model;
Section 11 states what the answer does and does not mean.

## 2. Terminology

- **Actor**: a simulated service. Has an identifier, a strategy, a
  serving capacity, and a reputation.
- **Strategy**: how an actor chooses its sending rate:
  `cooperative`, `selfish`, or `opportunistic` (Section 4.2).
- **Treaty**: a bilateral rate agreement between exactly two actors.
- **Alliance**: a named set of actors that enforce sanctions
  collectively (Section 7.3).
- **Violation**: sending above an active treaty's `rate_limit` to the
  other party in a single tick.
- **Violation proof**: the tamper-evident record of a violation
  (Section 6).
- **Sanction**: the consequence of a proven violation: reputation
  loss plus temporary throttling (Section 7).
- **Tick**: one discrete simulation step. All rates are per tick.
- **World**: one simulation instance: actors, treaties, alliances,
  and a seed. A world is deterministic given its seed.

## 3. Model overview

Time advances in ticks. In each tick:

1. Every actor chooses a desired sending rate toward every other
   actor, driven by its strategy and by whether an active treaty
   covers the pair (Section 4.2).
2. Sanction throttles are applied at the gate: sanctioned excess is
   dropped before it reaches the receiver and counted separately
   (Section 7.2).
3. Each receiver serves up to its `capacity` requests in total,
   preferring senders with higher reputation. Unserved requests are
   dropped and counted; they MUST NOT be silently delivered.
4. Where an active treaty covers a pair and the sender exceeded the
   treaty's `rate_limit`, a violation proof is recorded and sanctions
   are applied immediately (Sections 6–7).
5. Actors with no violation in the tick recover reputation slowly
   toward the neutral value (Section 8).

There is no network, no wire format, and no persistence in this
version. Actors, treaties, proofs, and alliances are in-memory
records; the "protocol" is the set of rules above.

## 4. Actors

### 4.1 Fields

| Field        | Type  | Constraints                                             |
|--------------|-------|---------------------------------------------------------|
| `actor_id`   | `str` | Unique within a world; duplicates MUST be rejected.     |
| `strategy`   | `str` | One of `cooperative`, `selfish`, `opportunistic`.       |
| `capacity`   | `int` | `>= 1`. Requests per tick the actor can serve in total. |
| `reputation` | `float` | In `[0, 1]`, default `0.5` (neutral).                 |

Invalid strategy, `capacity < 1`, or reputation outside `[0, 1]`
MUST raise `ValueError` at construction time rather than being
clamped silently.

### 4.2 Strategies

Exact rates are an implementation parameter and MUST be documented
in code. Qualitatively:

- **Cooperative** actors send at most the treaty rate limit where a
  treaty applies, or a modest baseline rate where none does. They
  never knowingly breach.
- **Selfish** actors send well above any limit, treaty or not. They
  are the load the protocol exists to discipline.
- **Opportunistic** actors comply while their reputation is high —
  reputation is worth protecting — and defect when reputation is
  already low (little left to lose) or when no treaty covers the
  pair (no agreement to breach).

The opportunistic rule is the model's main feedback loop: sanctions
push reputation down, which can flip an opportunist into defection,
which earns further sanctions. Whether that spiral or the recovery
rule (Section 8) wins is an empirical property of the chosen rates,
and the benchmark exists to measure it rather than assume it.

## 5. Treaties

### 5.1 Treaty format

| Field                 | Type              | Constraints / meaning                                                                 |
|-----------------------|-------------------|---------------------------------------------------------------------------------------|
| `treaty_id`           | `str`             | Identifier, unique by convention within a world.                                      |
| `parties`             | `tuple[str, str]` | Exactly two distinct actor ids. A treaty with itself is meaningless and MUST be rejected. |
| `rate_limit`          | `int`             | `>= 1`. Maximum requests per tick each party may send the other. Symmetric: the same limit binds both directions. |
| `duration`            | `int`             | `>= 1` ticks. The treaty is in force for `[created_tick, created_tick + duration)`.   |
| `sanction_reputation` | `float`           | In `(0, 1]`. Reputation subtracted per proven violation (floored at 0).               |
| `throttle_factor`     | `float`           | In `(0, 1)`. Multiplier on a violator's allowed rate while sanctioned. `0.5` halves it; values near 0 approach exclusion. |
| `created_tick`        | `int`             | Tick at which the treaty was proposed; the duration window starts here.               |
| `signatures`          | `set[str]`        | Actor ids that have signed. Only parties may sign.                                    |
| `status`              | `str`             | One of `proposed`, `active`, `expired`, `terminated`.                                 |

Note on signatures: in this simulation a "signature" is an actor id
in a set. It is **not** a cryptographic signature and proves nothing
about identity. Section 10.1 and Section 11 return to this.

### 5.2 Lifecycle

```
            sign (both parties)        duration elapses
 proposed ─────────────────────► active ─────────────────► expired
    │                              │
    └──────────── terminate ───────┴───── terminate ────► terminated
```

- **Propose.** A treaty is created in `proposed` status with an
  empty signature set. A proposed treaty constrains nothing: rates
  between the parties are judged against the no-treaty baseline, and
  exceeding `rate_limit` is not yet a violation.
- **Sign.** `sign(actor_id)` records a party's assent. Only a party
  MAY sign; a non-party signature MUST be rejected. Signing twice is
  a no-op, not an error. When both parties have signed a proposed
  treaty, it becomes `active` immediately.
- **Active.** While active and inside its duration window
  (`created_tick <= tick < created_tick + duration`), the treaty
  binds both parties: compliant sending is at most `rate_limit` per
  tick in each direction, and excess is a violation (Section 6).
  `is_active(tick)` reports exactly this condition.
- **Expire.** An active treaty past its duration MUST report
  `expired` via `refresh(tick)`; it MUST NOT silently remain active.
  Expiry is not a breach and carries no sanction. After expiry the
  pair returns to baseline rules unless a new treaty is signed.
  Implementations SHOULD refresh treaties each tick so status never
  lags reality.
- **Terminate.** Either party MAY terminate a proposed or active
  treaty unilaterally; `terminate(actor_id)` by a non-party MUST
  raise `ValueError`. Termination is the honest exit: an actor that
  no longer wants the terms leaves openly instead of breaching.
  Terminated and expired treaties are final; re-agreement means a
  new treaty.

`other_party(actor_id)` returns the counterpart of a party and MUST
raise `ValueError` for a non-party.

### 5.3 Coverage

A pair is *covered* in a tick if an active treaty names exactly
those two parties and the tick is inside its window. If more than
one active treaty covers the same pair (possible in principle,
discouraged in practice), the strictest — smallest `rate_limit` —
SHOULD govern, and a breach of it SHOULD be recorded against that
treaty. Worlds in this repository normally carry at most one treaty
per pair.

## 6. Violation proofs

### 6.1 Detection

Violation detection is observational, not accusatory: the world
counts what each sender actually sent each receiver in the tick. If
an active treaty covers the pair and the sent rate exceeds
`rate_limit`, that is a violation, recorded in the same tick.
Intent is irrelevant; a buggy client and a malicious one breach
identically, which is both a simplification and (Section 10.4) a
griefing surface.

### 6.2 Proof format

| Field           | Meaning                                                       |
|-----------------|---------------------------------------------------------------|
| `treaty_id`     | The treaty that was breached.                                 |
| `violator`      | Actor id that exceeded the limit.                             |
| `victim`        | The other party, who received the excess.                     |
| `tick`          | Tick in which the excess was observed.                        |
| `observed_rate` | Requests actually sent that tick. Must exceed `rate_limit` for the record to describe a violation. |
| `rate_limit`    | The limit in force, copied from the treaty so the proof stays interpretable after the treaty expires. |
| `evidence_hash` | `sha256` over the canonical field string (Section 6.3).       |

### 6.3 Verification

`evidence_hash` is the SHA-256 hex digest of a canonical string
built deterministically from every field above except the hash
itself. `verify()` recomputes the digest from the record's current
fields and returns whether it matches. Consequences:

- Tampering with **any** field — violator, victim, tick, rates,
  treaty — MUST cause verification to fail.
- A proof whose `verify()` fails MUST NOT be used to justify a
  sanction.
- In a correct run, the count of proofs that verify
  (`proofs_verified`) equals the violation count. A mismatch is a
  bug or tampering, never a rounding issue.

Honest limitation: the hash makes the record *tamper-evident*, not
*true*. It proves the record has not changed since it was hashed;
it does not prove the observation happened, because the observer
(the world) is trusted and the record is unsigned. A production
version would need the observer's signature over the observation,
and ideally the sender's own countersigned request log. This
version deliberately does not pretend otherwise. The byte-exact
canonical encoding is an implementation profile of this version; a
future interoperable version MUST pin it down field by field.

## 7. Sanctions

Sanctions are pre-agreed: the treaty itself names
`sanction_reputation` and `throttle_factor`, so a violator is held
to terms it signed, not to a penalty invented after the fact.

### 7.1 Reputation loss

Per proven violation, the violator's reputation decreases by the
treaty's `sanction_reputation`, floored at `0`. Reputation loss is
the portable consequence: it follows the actor into every other
relationship, because receivers prefer higher-reputation senders
when capacity is scarce (Section 3, step 3).

### 7.2 Throttling

For `sanction_ticks` (default 20) after a proven violation, the
violator's allowed rate toward the victim is multiplied by the
treaty's `throttle_factor`. Excess above the throttled rate is
dropped at the gate — before it can consume receiver capacity — and
counted as `sanctioned_dropped`, distinct from ordinary capacity
drops. Throttling is therefore protective as well as punitive: the
victim's capacity is shielded during the sanction window.

Repeated violations during a sanction window SHOULD extend or
refresh the window rather than stacking multipliers without bound;
the exact refresh rule is an implementation parameter that MUST be
documented in code. Sanctions expire: they are consequences with a
term, not permanent exile, unless violations keep renewing them.

### 7.3 Alliance collective enforcement

An **alliance** is a named set of members (`alliance_id`,
`members: set[str]`). Its one rule: a proven violation against one
member sanctions the violator with **every** member. The throttle of
Section 7.2 applies not only toward the victim but toward every
alliance-mate of the victim, for the same window and factor.

This is the protocol's deterrence multiplier. Breaching one member
of a large alliance costs access to all of them, so the expected
price of defection scales with alliance size while the gain (one
tick of excess toward one receiver) does not. It is also the
protocol's sharpest edge: collective enforcement amplifies false
positives and collusion exactly as much as it amplifies deterrence
(Sections 10.1 and 10.3).

Alliances do not sign treaties and do not send requests; membership
alone creates no rate agreement. A throttle toward an alliance-mate
applies whether or not a separate treaty covers that pair.

## 8. Reputation dynamics

Reputation is a single scalar in `[0, 1]`, starting at the neutral
`0.5`, with three forces acting on it:

1. **Loss**: `-sanction_reputation` per proven violation (floored
   at 0), applied immediately in the tick of the breach.
2. **Recovery**: a tick with no violation by the actor moves its
   reputation slowly back toward `0.5` at a documented rate.
   Recovery is deliberately slower than loss: one breach should
   cost more than one quiet tick repays, or sanctions are noise.
3. **Consequence**: receivers serve higher-reputation senders
   first, so reputation converts directly into delivered throughput
   under contention, and into nothing when capacity is abundant.
   Reputation only bites when it is scarce to be trusted.

Two failure shapes are worth naming. If recovery is too fast,
selfish actors treat sanctions as a tax and keep flooding; the
violation rate will not fall between the first and second halves of
a run. If recovery is too slow, one early breach permanently exiles
an actor, opportunists flip to defection (Section 4.2) and never
return, and the system manufactures the behaviour it punishes. The
metrics in Section 9 exist to show which shape a given parameter
set produces.

## 9. Metrics

A world run returns exactly these keys:

| Key                            | Meaning                                                                 |
|--------------------------------|-------------------------------------------------------------------------|
| `ticks`                        | Ticks simulated.                                                        |
| `actors`                       | Number of actors in the cast.                                           |
| `treaties_active`              | Treaties active (in force) for the run.                                 |
| `requests_sent`                | Total requests sent (after gate drops are excluded or included consistently — implementations MUST document which; this repository counts what senders emitted). |
| `requests_delivered`           | Requests actually served by receivers.                                  |
| `requests_dropped`             | Requests not served (capacity drops plus sanctioned drops, per implementation accounting; MUST be documented). |
| `cooperation_rate`             | Compliant sent / total sent. Compliant means within the treaty limit where a treaty applies, or within the baseline rate where none does. |
| `throughput`                   | `requests_delivered / ticks`. The useful-work rate.                     |
| `violations`                   | Proven violations recorded.                                             |
| `sanctions_applied`            | Sanction events applied (one per proven violation).                     |
| `sanctioned_dropped`           | Requests dropped at the gate by sanction throttles.                     |
| `violation_rate_first_half`    | Violations per tick in the first half of the run.                       |
| `violation_rate_second_half`   | Violations per tick in the second half. Sanction effectiveness shows as a fall from first to second. |
| `mean_reputation`              | Mean reputation at end of run.                                          |
| `min_reputation`               | Lowest reputation at end of run — who paid.                             |
| `proofs_verified`              | Proofs whose `verify()` passes. MUST equal `violations`.                |

The benchmark compares treaty and no-treaty worlds on an identical
cast and seed across selfish fractions `0.0`, `0.25`, and `0.5`, so
differences are attributable to the protocol, not to the cast.

## 10. Security considerations

This section is written as if the rules were deployed between real
services, because that is where the design's weaknesses are
instructive. None of the mitigations below are implemented beyond
what Sections 5–8 state; each entry ends with the residual risk.

### 10.1 False violation claims

*Threat.* A victim (or a compromised observer) fabricates a proof
against an honest actor. The hash (Section 6.3) does not prevent
this: anyone can hash invented fields. Under collective
enforcement, one false claim throttles the victim across a whole
alliance.

*Mitigations in this design.* Detection is observational by the
world, not accusatory by the victim; proofs are tamper-evident, so
a record cannot be quietly edited after the fact; sanctions are
time-boxed and reputation recovers.

*Residual.* The observer is fully trusted and proofs are unsigned.
A real deployment needs signed observations, sender-side request
logs that can be audited against claims, and a dispute path.
Without them, false claims are the protocol's largest hole.

### 10.2 Sybil actors

*Threat.* Reputation attaches to an identity. An actor that can
mint identities cheaply can flood from a disposable identity, absorb
sanctions on it, and return under a fresh one at neutral `0.5` —
or worse, flood from many identities at once, each under the treaty
limit, aggregating to far above it.

*Mitigations in this design.* None, beyond reputation starting at
neutral rather than trusted, so a fresh identity is not preferred
over an established cooperative one.

*Residual.* Identity cost is out of scope and load-bearing. Any real
version needs admission control, stake, or proof of personhood /
organisational identity, and per-identity limits must be reasoned
about in aggregate, not per identity.

### 10.3 Colluding alliances

*Threat.* Alliance members collude: they breach treaties with
outsiders in rotation (spreading reputation loss), refuse service
to non-members regardless of reputation, or coordinate false claims
(Section 10.1) to throttle a competitor everywhere at once.
Collective enforcement is a cartel tool as readily as a deterrent.

*Mitigations in this design.* Sanctions require a proven violation
of a signed treaty, so colluders cannot sanction an actor who stays
within its limits — within the model. Reputation is global, so
rotation still costs the group in aggregate service priority.

*Residual.* The model has no notion of market power, exit options,
or governance of alliance membership. Whether collective enforcement
is deterrence or cartel depends on institutions this simulation
does not contain.

### 10.4 Sanction griefing

*Threat.* An attacker provokes sanctions on a victim rather than
suffering them: spoofing the victim's identity as the sender of
excess traffic; inducing retries that push an honest client over
its limit; or signing a treaty with a `rate_limit` the counterparty
cannot actually meet, harvesting violations. Because detection is
intent-blind (Section 6.1), a buggy or manipulated client breaches
exactly like a malicious one.

*Mitigations in this design.* Sanctions are pre-agreed in the
treaty, so a party can refuse absurd terms before signing, and can
terminate openly (Section 5.2) instead of accumulating breaches.
Throttles expire and reputation recovers, bounding the damage of a
single griefing episode.

*Residual.* Sender authentication is assumed, not provided. Without
it, spoofed excess is indistinguishable from real excess, and
griefing is cheap.

### 10.5 Reputation whitewashing

*Threat.* An actor with ruined reputation abandons the identity and
rejoins at neutral `0.5` (the Sybil attack of Section 10.2 aimed at
history rather than rate), or behaves cooperatively just long
enough for recovery to restore it, then defects in a burst —
farming the recovery rule.

*Mitigations in this design.* Recovery is slow relative to loss
(Section 8), so burst-defect cycles pay more in sanctioned ticks
than they gain; neutral is not trusted, so a whitewashed identity
queues behind established cooperators under contention.

*Residual.* With free identities, whitewashing is always available
and caps how much any reputation system can punish. The model's
answer (slow recovery, neutral start) raises the price; it does not
close the hole.

### 10.6 Parameter abuse

`sanction_reputation` near `1` or `throttle_factor` near `0` turns
one breach into exile; a `duration` far beyond the relationship
locks parties into stale terms. These are visible in the treaty
before signing — that visibility is the mitigation — but a party
with no alternative counterparty may sign anyway. The protocol
makes terms explicit; it cannot make bargaining power equal.

## 11. Honest limits

- **Simulated actors, stylised strategies.** Three strategies and a
  scalar reputation are a teaching model. Real services have
  heterogeneous costs, partial observability, and humans who
  renegotiate. Results describe this model, not the world.
- **Trusted observer, unsigned proofs.** Violation detection assumes
  the world counts honestly. There is no cryptographic identity,
  no signed evidence, and no dispute process (Sections 6.3, 10.1).
- **No network.** No latency, loss, retries, clock skew, or partial
  failure. "Per tick" is a clean abstraction real rate agreements
  do not enjoy.
- **Bilateral, symmetric treaties.** Real agreements are often
  multilateral and asymmetric. Alliances add a multilateral
  enforcement layer, but treaty terms themselves remain pairwise.
- **Benchmark scope.** The benchmark varies one knob (selfish
  fraction) on one cast shape at one seed family. A cooperation or
  throughput gain there is a property of these parameters; changing
  rates, capacities, or sanction strength can shrink or reverse it,
  and the honest reading of any results table says so.
- **Not a governance proposal.** Nothing here should be read as a
  recommendation for moderating real communities or services
  without the identity, evidence, and dispute machinery Section 10
  identifies as missing.

## 12. Conformance

An implementation conforms to this specification if it:

1. Validates actor and treaty fields as Sections 4.1 and 5.1
   require, raising `ValueError` rather than clamping.
2. Implements the treaty lifecycle of Section 5.2, including
   party-only signing/termination and expiry that never silently
   stays active.
3. Records a verifiable proof per violation and applies sanctions
   only on proofs that verify (Sections 6–7).
4. Enforces sanctions collectively across the victim's alliance
   (Section 7.3) and recovers reputation toward neutral on quiet
   ticks (Section 8).
5. Serves by capacity with reputation preference, counts every
   drop, and returns exactly the metrics of Section 9.
6. Is deterministic given its seed, and can run the identical cast
   with treaties disabled as a baseline.

## 13. References

- RFC 2119 / RFC 8174 — normative keyword conventions (style only;
  see the status note at the top of this document).
- `CONTRACT.md` in this repository — the binding build contract this
  specification was written against.
- `bench/benchmark.py` — the treaty-vs-baseline measurement.
- `bin/diplomacy` — command-line entry point (`demo`, `bench`,
  `sim`).
