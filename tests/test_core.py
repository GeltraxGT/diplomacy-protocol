"""Slice A core tests: treaty lifecycle, sanctions, proofs, simulation.

Simulation research example with simulated actors.
"""

import unittest

from diplomacy import (
    Actor,
    Alliance,
    Treaty,
    ViolationProof,
    World,
    make_world,
)

EXPECTED_METRIC_KEYS = {
    "ticks",
    "actors",
    "treaties_active",
    "requests_sent",
    "requests_delivered",
    "requests_dropped",
    "cooperation_rate",
    "throughput",
    "violations",
    "sanctions_applied",
    "sanctioned_dropped",
    "violation_rate_first_half",
    "violation_rate_second_half",
    "mean_reputation",
    "min_reputation",
    "proofs_verified",
}


def signed_treaty(a="a", b="b", **overrides):
    params = dict(
        treaty_id=f"t-{a}-{b}",
        parties=(a, b),
        rate_limit=5,
        duration=100,
        sanction_reputation=0.15,
        throttle_factor=0.4,
        created_tick=0,
    )
    params.update(overrides)
    treaty = Treaty(**params)
    treaty.sign(a)
    treaty.sign(b)
    return treaty


class TestActorValidation(unittest.TestCase):
    def test_defaults(self):
        actor = Actor("a", "cooperative", 10)
        self.assertEqual(actor.reputation, 0.5)

    def test_invalid_strategy(self):
        with self.assertRaises(ValueError):
            Actor("a", "chaotic", 10)

    def test_invalid_capacity(self):
        for capacity in (0, -1):
            with self.assertRaises(ValueError):
                Actor("a", "selfish", capacity)

    def test_invalid_reputation(self):
        for reputation in (-0.1, 1.1):
            with self.assertRaises(ValueError):
                Actor("a", "selfish", 10, reputation=reputation)

    def test_reputation_bounds_ok(self):
        self.assertEqual(Actor("a", "selfish", 1, reputation=0).reputation, 0.0)
        self.assertEqual(Actor("a", "selfish", 1, reputation=1).reputation, 1.0)


class TestTreatyLifecycle(unittest.TestCase):
    def make(self, **overrides):
        params = dict(
            treaty_id="t1",
            parties=("a", "b"),
            rate_limit=5,
            duration=10,
            sanction_reputation=0.15,
            throttle_factor=0.4,
            created_tick=3,
        )
        params.update(overrides)
        return Treaty(**params)

    def test_propose_sign_active(self):
        treaty = self.make()
        self.assertEqual(treaty.status, "proposed")
        self.assertFalse(treaty.is_active(3))
        treaty.sign("a")
        self.assertEqual(treaty.status, "proposed")
        treaty.sign("b")
        self.assertEqual(treaty.status, "active")
        self.assertTrue(treaty.is_active(3))

    def test_signing_twice_is_noop(self):
        treaty = self.make()
        treaty.sign("a")
        treaty.sign("a")
        self.assertEqual(treaty.signatures, {"a"})
        self.assertEqual(treaty.status, "proposed")

    def test_non_party_cannot_sign(self):
        with self.assertRaises(ValueError):
            self.make().sign("mallory")

    def test_active_window_and_expiry_via_refresh(self):
        treaty = self.make()
        treaty.sign("a")
        treaty.sign("b")
        self.assertFalse(treaty.is_active(2))  # before created_tick
        self.assertTrue(treaty.is_active(12))  # 3 <= 12 < 3 + 10
        self.assertFalse(treaty.is_active(13))
        self.assertEqual(treaty.refresh(12), "active")
        self.assertEqual(treaty.refresh(13), "expired")
        self.assertEqual(treaty.status, "expired")
        self.assertFalse(treaty.is_active(5))

    def test_terminate_by_party(self):
        treaty = signed_treaty()
        treaty.terminate("a")
        self.assertEqual(treaty.status, "terminated")
        self.assertFalse(treaty.is_active(0))

    def test_terminate_proposed(self):
        treaty = self.make()
        treaty.terminate("b")
        self.assertEqual(treaty.status, "terminated")

    def test_non_party_cannot_terminate(self):
        with self.assertRaises(ValueError):
            signed_treaty().terminate("mallory")

    def test_other_party(self):
        treaty = self.make()
        self.assertEqual(treaty.other_party("a"), "b")
        self.assertEqual(treaty.other_party("b"), "a")
        with self.assertRaises(ValueError):
            treaty.other_party("mallory")

    def test_validation_errors(self):
        bad = [
            dict(parties=("a", "a")),
            dict(parties=("a",)),
            dict(parties=("a", "b", "c")),
            dict(rate_limit=0),
            dict(duration=0),
            dict(sanction_reputation=0),
            dict(sanction_reputation=1.5),
            dict(throttle_factor=0),
            dict(throttle_factor=1),
            dict(throttle_factor=1.5),
            dict(status="ratified"),
            dict(signatures={"mallory"}),
        ]
        for overrides in bad:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    self.make(**overrides)


class TestViolationProof(unittest.TestCase):
    def make(self):
        return ViolationProof(
            treaty_id="t1",
            violator="a",
            victim="b",
            tick=7,
            observed_rate=16,
            rate_limit=5,
        )

    def test_hash_filled_and_verifies(self):
        proof = self.make()
        self.assertEqual(len(proof.evidence_hash), 64)
        self.assertTrue(proof.verify())

    def test_same_fields_same_hash(self):
        self.assertEqual(self.make().evidence_hash, self.make().evidence_hash)

    def test_tampering_any_field_fails(self):
        for field_name, value in [
            ("treaty_id", "t2"),
            ("violator", "mallory"),
            ("victim", "mallory"),
            ("tick", 8),
            ("observed_rate", 5),
            ("rate_limit", 99),
            ("evidence_hash", "0" * 64),
        ]:
            with self.subTest(field=field_name):
                proof = self.make()
                setattr(proof, field_name, value)
                self.assertFalse(proof.verify())


class TestWorldValidation(unittest.TestCase):
    def test_duplicate_actor_ids_raise(self):
        with self.assertRaises(ValueError):
            World([Actor("a", "cooperative", 5), Actor("a", "selfish", 5)])

    def test_unknown_treaty_party_raises(self):
        with self.assertRaises(ValueError):
            World(
                [Actor("a", "cooperative", 5)],
                treaties=[signed_treaty("a", "ghost")],
            )

    def test_unknown_alliance_member_raises(self):
        with self.assertRaises(ValueError):
            World(
                [Actor("a", "cooperative", 5)],
                alliances=[Alliance("al", {"a", "ghost"})],
            )

    def test_run_ticks_validation(self):
        world = make_world()
        for ticks in (0, -5):
            with self.assertRaises(ValueError):
                world.run(ticks)

    def test_make_world_unknown_scenario(self):
        with self.assertRaises(ValueError):
            make_world(scenario="war")


class TestSanctions(unittest.TestCase):
    def test_sanction_applied_and_throttling(self):
        selfish = Actor("s", "selfish", 100)
        coop = Actor("c", "cooperative", 100)
        world = World([selfish, coop], treaties=[signed_treaty("s", "c")], seed=1)
        metrics = world.run(10)
        # One violation on tick 0, then throttled below the limit
        # (floor(5 * 0.4) = 2) for the sanction period: no re-offence.
        self.assertEqual(metrics["violations"], 1)
        self.assertEqual(metrics["sanctions_applied"], 1)
        self.assertEqual(metrics["proofs_verified"], 1)
        self.assertGreater(metrics["sanctioned_dropped"], 0)
        # Reputation paid the sanction, then slowly recovered.
        self.assertLess(selfish.reputation, 0.5)
        self.assertGreater(selfish.reputation, 0.5 - 0.15)
        self.assertEqual(coop.reputation, 0.5)

    def test_alliance_collective_enforcement(self):
        # Treaty only between violator and m1; alliance {m1, m2} means
        # the violator is also throttled toward m2, with whom it has
        # no treaty at all.
        actors = [
            Actor("v", "selfish", 100),
            Actor("m1", "cooperative", 100),
            Actor("m2", "cooperative", 100),
        ]
        world = World(
            actors,
            treaties=[signed_treaty("v", "m1")],
            alliances=[Alliance("al", {"m1", "m2"})],
            seed=1,
        )
        metrics = world.run(5)
        self.assertEqual(metrics["violations"], 1)  # only against m1
        # Ticks 1-4: desired >= 15 toward each of m1 and m2, cap 2
        # each, so at least 13 + 13 dropped per tick at the gate.
        self.assertGreaterEqual(metrics["sanctioned_dropped"], 4 * 26)

    def test_no_treaty_no_violations(self):
        world = World(
            [Actor("s", "selfish", 100), Actor("c", "cooperative", 100)], seed=1
        )
        metrics = world.run(20)
        self.assertEqual(metrics["violations"], 0)
        self.assertEqual(metrics["sanctions_applied"], 0)
        self.assertEqual(metrics["sanctioned_dropped"], 0)
        self.assertLess(metrics["cooperation_rate"], 0.5)

    def test_expired_treaty_stops_enforcing(self):
        actors = [Actor("s", "selfish", 100), Actor("c", "cooperative", 100)]
        treaty = signed_treaty("s", "c", duration=2)
        world = World(actors, treaties=[treaty], seed=1)
        metrics = world.run(30)
        self.assertEqual(metrics["violations"], 1)  # tick 0 only
        self.assertEqual(treaty.status, "expired")
        self.assertEqual(metrics["treaties_active"], 0)

    def test_opportunistic_complies_under_treaty_defects_without(self):
        def build(with_treaty):
            actors = [
                Actor("o", "opportunistic", 100),
                Actor("c", "cooperative", 100),
            ]
            treaties = [signed_treaty("o", "c")] if with_treaty else []
            return World(actors, treaties=treaties, seed=1).run(20)

        self.assertEqual(build(True)["violations"], 0)
        self.assertEqual(build(True)["cooperation_rate"], 1.0)
        self.assertLess(build(False)["cooperation_rate"], 1.0)


class TestSimulationMetrics(unittest.TestCase):
    def test_metrics_exact_keys_and_accounting(self):
        metrics = make_world().run(50)
        self.assertEqual(set(metrics), EXPECTED_METRIC_KEYS)
        self.assertEqual(metrics["ticks"], 50)
        self.assertEqual(metrics["actors"], 10)
        self.assertEqual(
            metrics["requests_sent"],
            metrics["requests_delivered"] + metrics["requests_dropped"],
        )
        self.assertEqual(metrics["proofs_verified"], metrics["violations"])
        self.assertAlmostEqual(
            metrics["throughput"], metrics["requests_delivered"] / 50
        )

    def test_determinism_same_seed(self):
        first = make_world(seed=123).run(100)
        second = make_world(seed=123).run(100)
        self.assertEqual(first, second)
        baseline_a = make_world(seed=7, treaties=False).run(100)
        baseline_b = make_world(seed=7, treaties=False).run(100)
        self.assertEqual(baseline_a, baseline_b)

    def test_make_world_cast_and_baseline_identity(self):
        treaty_world = make_world()
        baseline_world = make_world(treaties=False)
        self.assertGreaterEqual(len(treaty_world.actors), 8)
        strategies = {a.strategy for a in treaty_world.actors}
        self.assertEqual(
            strategies, {"cooperative", "selfish", "opportunistic"}
        )
        self.assertGreaterEqual(len(treaty_world.alliances), 1)
        # Identical cast, same seed: ids/strategies/capacities match,
        # but the baseline has no treaties or alliances.
        self.assertEqual(
            [(a.actor_id, a.strategy, a.capacity) for a in treaty_world.actors],
            [(a.actor_id, a.strategy, a.capacity) for a in baseline_world.actors],
        )
        self.assertEqual(baseline_world.treaties, [])
        self.assertEqual(baseline_world.alliances, [])

    def test_treaties_help_qualitative_ordering(self):
        treaty = make_world(seed=42, treaties=True).run(200)
        baseline = make_world(seed=42, treaties=False).run(200)
        # Cooperation measurably higher under treaties + sanctions.
        self.assertGreater(treaty["cooperation_rate"], baseline["cooperation_rate"])
        self.assertGreater(treaty["cooperation_rate"], 0.9)
        self.assertLess(baseline["cooperation_rate"], 0.5)
        # Sanctions bite: violation rate falls in the second half.
        self.assertGreater(treaty["violations"], 0)
        self.assertLess(
            treaty["violation_rate_second_half"],
            treaty["violation_rate_first_half"],
        )
        self.assertEqual(baseline["violations"], 0)
        # Far fewer requests dropped for the same delivered load.
        self.assertLess(treaty["requests_dropped"], baseline["requests_dropped"])
        self.assertGreater(treaty["sanctioned_dropped"], 0)
        # Reputation consequences land on violators.
        self.assertLess(treaty["min_reputation"], baseline["min_reputation"])
        self.assertLess(treaty["mean_reputation"], baseline["mean_reputation"])
        self.assertEqual(treaty["proofs_verified"], treaty["violations"])


if __name__ == "__main__":
    unittest.main()
