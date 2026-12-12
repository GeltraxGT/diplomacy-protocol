"""Diplomacy Protocol core simulation.

Simulation research example with simulated actors -- not a production
governance system and not an IETF document.  Python standard library only.

Model summary
-------------
Services (actors) send requests to each other every tick.  Pairs may be
covered by a signed treaty that caps the rate each party may send the
other.  Exceeding an active treaty's cap in a tick is a violation: it
produces a verifiable :class:`ViolationProof`, costs the violator
reputation, and throttles the violator's allowed rate toward the victim
(and toward every alliance-mate of the victim) for a sanction period.
Receivers serve up to their capacity per tick, preferring senders with
higher reputation, so reputation has operational consequences.

Documented strategy rates (Slice A's choice, per CONTRACT.md)
-------------------------------------------------------------
``BASELINE_RATE = 5``
    The modest rate a cooperative actor sends when no treaty covers a
    pair, and also the compliance yardstick where no treaty applies.
Cooperative
    Sends ``min(BASELINE_RATE, treaty.rate_limit)`` under a treaty,
    ``BASELINE_RATE`` without one.  Never knowingly violates.
Selfish
    Sends ``3 * applicable_limit`` plus a seeded jitter of 0..2, where
    ``applicable_limit`` is the treaty ``rate_limit`` or, with no
    treaty, ``BASELINE_RATE``.  Well above any limit, every tick --
    only the sanction gate (below) ever brings its effective rate down.
Opportunistic
    Complies like a cooperative actor while a treaty covers the pair
    *and* its reputation is at least
    ``OPPORTUNISTIC_REPUTATION_THRESHOLD`` (0.35): a good name is worth
    keeping.  Otherwise -- no treaty, or reputation already low so
    there is little left to lose -- it defects at
    ``ceil(2.5 * applicable_limit)`` plus seeded jitter of 0..2.

Sanctions and reputation dynamics
---------------------------------
* A proven violation immediately costs ``treaty.sanction_reputation``
  reputation (floored at 0.0), once per violation.
* The violator's allowed rate toward the victim, and toward every
  alliance-mate of the victim (collective enforcement, even where no
  treaty covers that pair), is capped at
  ``floor(applicable_limit * treaty.throttle_factor)`` starting the
  tick after the violation.  Excess desired requests are dropped at
  the gate and counted as ``sanctioned_dropped``; they never enter
  the network, so they cannot themselves be new violations.
* The first sanction against a given victim lasts ``sanction_ticks``
  (default 20).  Repeat violations against the same victim escalate:
  the duration doubles per repeat (20, 40, 80, ...), capped at
  ``8 * sanction_ticks``.  Escalation is what makes the violation
  rate fall in the second half of a run: a persistently selfish actor
  spends ever-longer stretches throttled below the limit between
  offences, instead of re-offending on a fixed period forever.
* A tick in which an actor commits no violation moves its reputation
  ``REPUTATION_RECOVERY_RATE`` (0.002) toward 0.5, never overshooting.
  Sanctions are therefore consequences, not permanent exile, unless
  violations repeat.

Accounting definitions
----------------------
``requests_sent`` counts requests that pass the sanction gate and enter
the network; ``requests_sent == requests_delivered + requests_dropped``
always.  ``sanctioned_dropped`` is reported separately (attempted =
sent + sanctioned_dropped).  A pair-tick's sent requests are compliant
when the effective rate is within the treaty limit where a treaty
applies, or within ``BASELINE_RATE`` where none does;
``cooperation_rate`` is compliant sent / total sent.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field

__all__ = [
    "Actor",
    "Treaty",
    "ViolationProof",
    "Alliance",
    "World",
    "make_world",
    "BASELINE_RATE",
    "SELFISH_MULTIPLIER",
    "OPPORTUNISTIC_DEFECT_MULTIPLIER",
    "OPPORTUNISTIC_REPUTATION_THRESHOLD",
    "REPUTATION_RECOVERY_RATE",
    "DEFAULT_SANCTION_TICKS",
]

BASELINE_RATE = 5
SELFISH_MULTIPLIER = 3
OPPORTUNISTIC_DEFECT_MULTIPLIER = 2.5
OPPORTUNISTIC_REPUTATION_THRESHOLD = 0.35
REPUTATION_RECOVERY_RATE = 0.002
DEFAULT_SANCTION_TICKS = 20
_MAX_SANCTION_ESCALATION = 8  # duration cap, as a multiple of sanction_ticks

_STRATEGIES = ("cooperative", "selfish", "opportunistic")
_TREATY_STATUSES = ("proposed", "active", "expired", "terminated")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass
class Actor:
    """A simulated service that sends and serves requests."""

    actor_id: str
    strategy: str
    capacity: int
    reputation: float = 0.5

    def __post_init__(self) -> None:
        if not isinstance(self.actor_id, str) or not self.actor_id:
            raise ValueError("actor_id must be a non-empty string")
        if self.strategy not in _STRATEGIES:
            raise ValueError(
                f"strategy must be one of {_STRATEGIES}, got {self.strategy!r}"
            )
        if not _is_int(self.capacity) or self.capacity < 1:
            raise ValueError("capacity must be an integer >= 1")
        if not (0.0 <= float(self.reputation) <= 1.0):
            raise ValueError("reputation must be in [0, 1]")
        self.reputation = float(self.reputation)


@dataclass
class Treaty:
    """A bilateral rate/trust agreement between exactly two parties.

    Lifecycle: ``proposed`` --(both parties sign)--> ``active``
    --(duration elapses, via :meth:`refresh`)--> ``expired``, or
    ``proposed``/``active`` --(:meth:`terminate` by a party)-->
    ``terminated``.
    """

    treaty_id: str
    parties: tuple[str, str]
    rate_limit: int
    duration: int
    sanction_reputation: float
    throttle_factor: float
    created_tick: int = 0
    signatures: set[str] = field(default_factory=set)
    status: str = "proposed"

    def __post_init__(self) -> None:
        if not isinstance(self.treaty_id, str) or not self.treaty_id:
            raise ValueError("treaty_id must be a non-empty string")
        parties = tuple(self.parties)
        if len(parties) != 2 or parties[0] == parties[1]:
            raise ValueError("a treaty needs exactly two distinct parties")
        if not all(isinstance(p, str) and p for p in parties):
            raise ValueError("treaty parties must be non-empty strings")
        self.parties = (parties[0], parties[1])
        if not _is_int(self.rate_limit) or self.rate_limit < 1:
            raise ValueError("rate_limit must be an integer >= 1")
        if not _is_int(self.duration) or self.duration < 1:
            raise ValueError("duration must be an integer >= 1")
        if not (0.0 < float(self.sanction_reputation) <= 1.0):
            raise ValueError("sanction_reputation must be in (0, 1]")
        if not (0.0 < float(self.throttle_factor) < 1.0):
            raise ValueError("throttle_factor must be in (0, 1)")
        if not _is_int(self.created_tick) or self.created_tick < 0:
            raise ValueError("created_tick must be an integer >= 0")
        self.sanction_reputation = float(self.sanction_reputation)
        self.throttle_factor = float(self.throttle_factor)
        self.signatures = set(self.signatures)
        if not self.signatures.issubset(set(self.parties)):
            raise ValueError("signatures must come from treaty parties")
        if self.status not in _TREATY_STATUSES:
            raise ValueError(
                f"status must be one of {_TREATY_STATUSES}, got {self.status!r}"
            )
        # A treaty constructed already fully signed is active, so callers
        # cannot create a "proposed" treaty that secretly has both names.
        if self.status == "proposed" and set(self.parties) <= self.signatures:
            self.status = "active"

    def other_party(self, actor_id: str) -> str:
        """Return the counterpart of ``actor_id``; raise for non-parties."""
        if actor_id == self.parties[0]:
            return self.parties[1]
        if actor_id == self.parties[1]:
            return self.parties[0]
        raise ValueError(f"{actor_id!r} is not a party to treaty {self.treaty_id!r}")

    def sign(self, actor_id: str) -> None:
        """Sign as a party.  Signing twice is a no-op.

        When both parties have signed a proposed treaty it becomes
        ``active``.  Non-parties raise ``ValueError``; signing a
        terminated or expired treaty raises ``ValueError``.
        """
        self.other_party(actor_id)  # raises for non-parties
        if self.status in ("terminated", "expired"):
            raise ValueError(f"cannot sign a {self.status} treaty")
        self.signatures.add(actor_id)
        if self.status == "proposed" and set(self.parties) <= self.signatures:
            self.status = "active"

    def is_active(self, tick: int) -> bool:
        """True iff active and ``created_tick <= tick < created + duration``."""
        return (
            self.status == "active"
            and self.created_tick <= tick < self.created_tick + self.duration
        )

    def refresh(self, tick: int) -> str:
        """Expire an active treaty whose duration has elapsed by ``tick``.

        Returns the (possibly updated) status.  An active treaty past
        its duration never silently stays active once refreshed.
        """
        if self.status == "active" and tick >= self.created_tick + self.duration:
            self.status = "expired"
        return self.status

    def terminate(self, actor_id: str) -> None:
        """Terminate a proposed/active treaty; only a party may do so.

        Terminating an already terminated/expired treaty is a no-op
        (its final status is preserved).  Non-parties raise.
        """
        self.other_party(actor_id)  # raises for non-parties
        if self.status in ("proposed", "active"):
            self.status = "terminated"


@dataclass
class ViolationProof:
    """A verifiable record of one proven treaty violation.

    ``evidence_hash`` is the sha256 of the canonical field string
    ``treaty_id|violator|victim|tick|observed_rate|rate_limit``.
    Leave it empty at construction and it is filled in; tampering with
    any field (or the hash) afterwards makes :meth:`verify` fail.
    """

    treaty_id: str
    violator: str
    victim: str
    tick: int
    observed_rate: int
    rate_limit: int
    evidence_hash: str = ""

    def __post_init__(self) -> None:
        if not self.evidence_hash:
            self.evidence_hash = self.compute_hash()

    def canonical(self) -> str:
        return "|".join(
            [
                str(self.treaty_id),
                str(self.violator),
                str(self.victim),
                str(self.tick),
                str(self.observed_rate),
                str(self.rate_limit),
            ]
        )

    def compute_hash(self) -> str:
        return hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()

    def verify(self) -> bool:
        """Recompute the hash over the current fields and compare."""
        return self.evidence_hash == self.compute_hash()


@dataclass
class Alliance:
    """A named set of actors that enforce sanctions collectively.

    A proven violation against one member throttles the violator
    toward every member (see :class:`World`), not just the victim.
    """

    alliance_id: str
    members: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if not isinstance(self.alliance_id, str) or not self.alliance_id:
            raise ValueError("alliance_id must be a non-empty string")
        self.members = set(self.members)
        if not self.members:
            raise ValueError("an alliance needs at least one member")
        if not all(isinstance(m, str) and m for m in self.members):
            raise ValueError("alliance members must be non-empty strings")


class World:
    """The simulation: actors, treaties, alliances, seeded randomness.

    Deterministic given ``seed``: the only randomness is a small
    seeded jitter on defecting actors' desired rates, drawn in a fixed
    sender/receiver order each tick.
    """

    def __init__(
        self,
        actors: list[Actor],
        treaties: list[Treaty] = (),
        alliances: list[Alliance] = (),
        seed: int = 42,
        sanction_ticks: int = DEFAULT_SANCTION_TICKS,
    ) -> None:
        self.actors: list[Actor] = list(actors)
        ids = [a.actor_id for a in self.actors]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate actor ids")
        if not self.actors:
            raise ValueError("a world needs at least one actor")
        self._by_id = {a.actor_id: a for a in self.actors}
        self.treaties: list[Treaty] = list(treaties)
        for treaty in self.treaties:
            for party in treaty.parties:
                if party not in self._by_id:
                    raise ValueError(f"treaty party {party!r} is not an actor")
        self._treaties_by_pair: dict[frozenset, list[Treaty]] = {}
        for treaty in self.treaties:
            self._treaties_by_pair.setdefault(frozenset(treaty.parties), []).append(
                treaty
            )
        self.alliances: list[Alliance] = list(alliances)
        for alliance in self.alliances:
            unknown = alliance.members - set(self._by_id)
            if unknown:
                raise ValueError(f"alliance members not actors: {sorted(unknown)}")
        if not _is_int(sanction_ticks) or sanction_ticks < 1:
            raise ValueError("sanction_ticks must be an integer >= 1")
        self.sanction_ticks = sanction_ticks
        self.seed = seed
        self._rng = random.Random(seed)
        self._tick = 0
        self.proofs: list[ViolationProof] = []
        # (violator, target) -> [start_tick, expiry_tick_exclusive, cap_rate]
        self._sanctions: dict[tuple[str, str], list] = {}
        # (violator, victim) -> number of proven violations so far,
        # driving escalating sanction durations.
        self._offence_count: dict[tuple[str, str], int] = {}

    # -- helpers -----------------------------------------------------

    def actor(self, actor_id: str) -> Actor:
        return self._by_id[actor_id]

    def _active_treaty(self, a: str, b: str, tick: int) -> Treaty | None:
        """Strictest active treaty covering the pair at ``tick``, if any."""
        covering = [
            t
            for t in self._treaties_by_pair.get(frozenset((a, b)), ())
            if t.is_active(tick)
        ]
        if not covering:
            return None
        return min(covering, key=lambda t: (t.rate_limit, t.treaty_id))

    def _desired_rate(self, sender: Actor, treaty: Treaty | None) -> int:
        """Strategy-driven desired rate (see module docstring for rates)."""
        limit = treaty.rate_limit if treaty is not None else BASELINE_RATE
        if sender.strategy == "cooperative":
            return min(BASELINE_RATE, limit)
        if sender.strategy == "selfish":
            return SELFISH_MULTIPLIER * limit + self._rng.randint(0, 2)
        # opportunistic
        if (
            treaty is not None
            and sender.reputation >= OPPORTUNISTIC_REPUTATION_THRESHOLD
        ):
            return min(BASELINE_RATE, limit)
        return math.ceil(OPPORTUNISTIC_DEFECT_MULTIPLIER * limit) + self._rng.randint(
            0, 2
        )

    def _apply_sanction(
        self, treaty: Treaty, violator: str, victim: str, tick: int
    ) -> None:
        """Reputation loss + throttling toward victim and alliance-mates."""
        actor = self._by_id[violator]
        actor.reputation = max(0.0, actor.reputation - treaty.sanction_reputation)

        key = (violator, victim)
        self._offence_count[key] = self._offence_count.get(key, 0) + 1
        repeats = self._offence_count[key]
        duration = min(
            self.sanction_ticks * (2 ** (repeats - 1)),
            self.sanction_ticks * _MAX_SANCTION_ESCALATION,
        )
        # Gate applies from the next tick, for `duration` ticks.
        expiry = tick + 1 + duration

        targets = {victim}
        for alliance in self.alliances:
            if victim in alliance.members:
                targets |= alliance.members
        targets.discard(violator)
        for target in targets:
            pair_treaty = self._active_treaty(violator, target, tick)
            limit = pair_treaty.rate_limit if pair_treaty is not None else BASELINE_RATE
            cap = math.floor(limit * treaty.throttle_factor)
            existing = self._sanctions.get((violator, target))
            start = tick + 1
            if existing is not None and existing[1] > tick:
                # Keep the stricter cap, earliest start, latest expiry.
                cap = min(cap, existing[2])
                start = min(start, existing[0])
                expiry = max(expiry, existing[1])
            self._sanctions[(violator, target)] = [start, expiry, cap]

    # -- simulation --------------------------------------------------

    def run(self, ticks: int) -> dict:
        """Run ``ticks`` ticks and return the metrics dict (exact keys).

        State (reputation, sanctions, treaty status, tick counter)
        persists across calls; metrics describe this run only.
        ``treaties_active`` counts treaties active on the run's last
        tick.  Violation halves split the run at ``ticks // 2``.
        """
        if not _is_int(ticks) or ticks < 1:
            raise ValueError("ticks must be an integer >= 1")

        start = self._tick
        split = ticks // 2
        sent = delivered = dropped = 0
        compliant_sent = 0
        violations = sanctions_applied = sanctioned_dropped = 0
        violations_first = violations_second = 0
        proofs_before = len(self.proofs)

        for offset in range(ticks):
            tick = start + offset
            for treaty in self.treaties:
                treaty.refresh(tick)

            # 1. Desired rates, sanction gate, violation detection.
            #    incoming[receiver] = list of (sender_id, effective_rate)
            incoming: dict[str, list[tuple[str, int]]] = {
                a.actor_id: [] for a in self.actors
            }
            violators_this_tick: set[str] = set()
            for sender in self.actors:
                for receiver in self.actors:
                    if receiver.actor_id == sender.actor_id:
                        continue
                    treaty = self._active_treaty(
                        sender.actor_id, receiver.actor_id, tick
                    )
                    desired = self._desired_rate(sender, treaty)
                    effective = desired
                    sanction = self._sanctions.get(
                        (sender.actor_id, receiver.actor_id)
                    )
                    if sanction is not None and sanction[0] <= tick < sanction[1]:
                        effective = min(desired, sanction[2])
                        sanctioned_dropped += desired - effective
                    sent += effective
                    limit = (
                        treaty.rate_limit if treaty is not None else BASELINE_RATE
                    )
                    if effective <= limit:
                        compliant_sent += effective
                    if treaty is not None and effective > treaty.rate_limit:
                        proof = ViolationProof(
                            treaty_id=treaty.treaty_id,
                            violator=sender.actor_id,
                            victim=receiver.actor_id,
                            tick=tick,
                            observed_rate=effective,
                            rate_limit=treaty.rate_limit,
                        )
                        self.proofs.append(proof)
                        violations += 1
                        sanctions_applied += 1
                        if offset < split:
                            violations_first += 1
                        else:
                            violations_second += 1
                        violators_this_tick.add(sender.actor_id)
                        self._apply_sanction(
                            treaty, sender.actor_id, receiver.actor_id, tick
                        )
                    if effective > 0:
                        incoming[receiver.actor_id].append(
                            (sender.actor_id, effective)
                        )

            # 2. Serving: up to capacity per receiver, higher-reputation
            #    senders first (reputation after this tick's sanctions,
            #    so a fresh violator is deprioritised immediately).
            #    Ties break by sender id for determinism.  Unserved
            #    requests are dropped and counted, never delivered.
            for receiver in self.actors:
                queue = sorted(
                    incoming[receiver.actor_id],
                    key=lambda item: (-self._by_id[item[0]].reputation, item[0]),
                )
                remaining = receiver.capacity
                for _sender_id, count in queue:
                    served = min(count, remaining)
                    delivered += served
                    dropped += count - served
                    remaining -= served

            # 3. Reputation recovery for actors clean this tick.
            for actor in self.actors:
                if actor.actor_id in violators_this_tick:
                    continue
                if actor.reputation < 0.5:
                    actor.reputation = min(
                        0.5, actor.reputation + REPUTATION_RECOVERY_RATE
                    )
                elif actor.reputation > 0.5:
                    actor.reputation = max(
                        0.5, actor.reputation - REPUTATION_RECOVERY_RATE
                    )

        self._tick = start + ticks
        last_tick = start + ticks - 1
        reputations = [a.reputation for a in self.actors]
        first_len = split
        second_len = ticks - split
        run_proofs = self.proofs[proofs_before:]

        return {
            "ticks": ticks,
            "actors": len(self.actors),
            "treaties_active": sum(
                1 for t in self.treaties if t.is_active(last_tick)
            ),
            "requests_sent": sent,
            "requests_delivered": delivered,
            "requests_dropped": dropped,
            "cooperation_rate": (compliant_sent / sent) if sent else 0.0,
            "throughput": delivered / ticks,
            "violations": violations,
            "sanctions_applied": sanctions_applied,
            "sanctioned_dropped": sanctioned_dropped,
            "violation_rate_first_half": (
                violations_first / first_len if first_len else 0.0
            ),
            "violation_rate_second_half": (
                violations_second / second_len if second_len else 0.0
            ),
            "mean_reputation": sum(reputations) / len(reputations),
            "min_reputation": min(reputations),
            "proofs_verified": sum(1 for p in run_proofs if p.verify()),
        }


def make_world(
    scenario: str = "mixed", seed: int = 42, treaties: bool = True
) -> World:
    """Build the documented default cast.

    ``"mixed"`` cast (10 actors, capacity 36 each, reputation 0.5):
    ``coop-1``..``coop-4`` cooperative, ``selfish-1``..``selfish-3``
    selfish, ``opp-1``..``opp-3`` opportunistic.  Capacity 36 roughly
    matches the compliant treaty-world load per receiver, so raw
    throughput is capacity-bound in both worlds -- treaties show up in
    cooperation and dropped requests, not in magically exceeding
    capacity.

    With ``treaties=True`` every pair is covered by a signed treaty
    (rate_limit 5, duration 10000, sanction_reputation 0.15,
    throttle_factor 0.4) and the cooperative + opportunistic actors
    form the ``compliance-alliance`` for collective enforcement.
    With ``treaties=False`` the identical cast (fresh objects, same
    seed) runs with no treaties and no alliances: the benchmark
    baseline.
    """
    if scenario != "mixed":
        raise ValueError(f"unknown scenario {scenario!r}; only 'mixed' exists")

    cast: list[tuple[str, str]] = (
        [(f"coop-{i}", "cooperative") for i in range(1, 5)]
        + [(f"selfish-{i}", "selfish") for i in range(1, 4)]
        + [(f"opp-{i}", "opportunistic") for i in range(1, 4)]
    )
    actors = [
        Actor(actor_id=name, strategy=strategy, capacity=36)
        for name, strategy in cast
    ]
    if not treaties:
        return World(actors, seed=seed)

    treaty_list: list[Treaty] = []
    names = [name for name, _ in cast]
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            treaty = Treaty(
                treaty_id=f"treaty-{a}-{b}",
                parties=(a, b),
                rate_limit=BASELINE_RATE,
                duration=10000,
                sanction_reputation=0.15,
                throttle_factor=0.4,
                created_tick=0,
            )
            treaty.sign(a)
            treaty.sign(b)
            treaty_list.append(treaty)
    alliance = Alliance(
        alliance_id="compliance-alliance",
        members={name for name, strategy in cast if strategy != "selfish"},
    )
    return World(actors, treaties=treaty_list, alliances=[alliance], seed=seed)
