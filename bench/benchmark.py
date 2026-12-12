#!/usr/bin/env python3
"""Treaty vs no-treaty benchmark for the Diplomacy Protocol.

Runs identical casts (same actor ids, strategies, capacities, and seed)
with treaties + alliance enforcement on, and with no treaties at all,
across selfish fractions 0.0 / 0.25 / 0.5, and writes bench/results.json
from the real core simulation.

Honesty rule: if the `diplomacy` core package is not importable, this
script exits 2 and writes nothing. It never fabricates numbers. On a
branch where the core has not merged yet that is the expected outcome;
integration regenerates results.json against the merged core.

Exit codes: 0 success, 2 usage error or core absent, 1 runtime error.

Python standard library only.
"""

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SELFISH_FRACTIONS = (0.0, 0.25, 0.5)
CAST_SIZE = 12
CAPACITY = 30
RATE_LIMIT = 5
SANCTION_REPUTATION = 0.1
THROTTLE_FACTOR = 0.5
DEFAULT_TICKS = 200
DEFAULT_SEED = 42
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "results.json"

METRIC_KEYS = (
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
)


def load_core():
    """Import the diplomacy core, or return None if it is absent."""
    try:
        import diplomacy
    except Exception:
        return None
    return diplomacy


def build_cast(core, selfish_fraction):
    """Fresh actor objects for one run.

    The cast is a pure function of the selfish fraction: the first
    `round(fraction * CAST_SIZE)` actors are selfish, the rest
    alternate cooperative / opportunistic (opportunists are the actors
    whose behaviour a treaty can actually change: they defect with no
    treaty covering the pair and comply while reputation is worth
    protecting). Treaty and baseline runs each build their own fresh
    objects from this same function, so the casts are identical and
    neither run can mutate the other's actors (reputation included).
    """
    selfish_count = round(selfish_fraction * CAST_SIZE)
    actors = []
    for index in range(CAST_SIZE):
        if index < selfish_count:
            strategy = "selfish"
        elif (index - selfish_count) % 2 == 0:
            strategy = "cooperative"
        else:
            strategy = "opportunistic"
        actors.append(
            core.Actor(
                actor_id="actor-%02d" % index,
                strategy=strategy,
                capacity=CAPACITY,
                reputation=0.5,
            )
        )
    return actors


def build_treaties(core, actors, ticks):
    """A signed treaty for every pair, in force for the whole run."""
    treaties = []
    ids = [actor.actor_id for actor in actors]
    for i, first in enumerate(ids):
        for second in ids[i + 1:]:
            treaty = core.Treaty(
                treaty_id="treaty-%s-%s" % (first, second),
                parties=(first, second),
                rate_limit=RATE_LIMIT,
                duration=ticks,
                sanction_reputation=SANCTION_REPUTATION,
                throttle_factor=THROTTLE_FACTOR,
                created_tick=0,
                signatures=set(),
                status="proposed",
            )
            treaty.sign(first)
            treaty.sign(second)
            treaties.append(treaty)
    return treaties


def build_alliances(core, actors, selfish_fraction):
    """One alliance of the non-selfish actors (collective enforcement)."""
    selfish_count = round(selfish_fraction * CAST_SIZE)
    member_ids = {actor.actor_id for actor in actors[selfish_count:]}
    if len(member_ids) < 2:
        return []
    return [core.Alliance(alliance_id="alliance-non-selfish",
                          members=member_ids)]


def run_one(core, selfish_fraction, treaties_on, ticks, seed):
    actors = build_cast(core, selfish_fraction)
    if treaties_on:
        treaties = build_treaties(core, actors, ticks)
        alliances = build_alliances(core, actors, selfish_fraction)
    else:
        # Baseline: identical cast and seed, no treaties, no alliances.
        treaties = []
        alliances = []
    world = core.World(
        actors=actors, treaties=treaties, alliances=alliances, seed=seed
    )
    metrics = world.run(ticks)
    missing = [key for key in METRIC_KEYS if key not in metrics]
    if missing:
        raise RuntimeError(
            "core metrics missing keys: %s" % ", ".join(missing)
        )
    return {key: metrics[key] for key in METRIC_KEYS}


def run_benchmark(core, ticks=DEFAULT_TICKS, seed=DEFAULT_SEED):
    """Run all fractions both ways; return the results document."""
    rows = []
    for fraction in SELFISH_FRACTIONS:
        treaty = run_one(core, fraction, True, ticks, seed)
        baseline = run_one(core, fraction, False, ticks, seed)
        rows.append(
            {
                "selfish_fraction": fraction,
                "selfish_actors": round(fraction * CAST_SIZE),
                "treaty": treaty,
                "baseline_no_treaty": baseline,
                "delta_treaty_minus_baseline": {
                    "cooperation_rate": (
                        treaty["cooperation_rate"]
                        - baseline["cooperation_rate"]
                    ),
                    "throughput": (
                        treaty["throughput"] - baseline["throughput"]
                    ),
                    "requests_delivered": (
                        treaty["requests_delivered"]
                        - baseline["requests_delivered"]
                    ),
                    "requests_dropped": (
                        treaty["requests_dropped"]
                        - baseline["requests_dropped"]
                    ),
                    "violations": (
                        treaty["violations"] - baseline["violations"]
                    ),
                },
            }
        )
    return {
        "benchmark": "diplomacy-protocol treaty vs no-treaty baseline",
        "note": (
            "Simulated actors; numbers describe this model under the "
            "stated parameters, not real services. Treaty and baseline "
            "runs use identical casts and seed; only treaties and the "
            "alliance differ."
        ),
        "parameters": {
            "cast_size": CAST_SIZE,
            "capacity_per_actor": CAPACITY,
            "treaty_rate_limit": RATE_LIMIT,
            "sanction_reputation": SANCTION_REPUTATION,
            "throttle_factor": THROTTLE_FACTOR,
            "ticks": ticks,
            "seed": seed,
            "selfish_fractions": list(SELFISH_FRACTIONS),
            "alliance": "all non-selfish actors, treaty runs only",
            "cast_composition": (
                "selfish actors per fraction; remainder alternates "
                "cooperative / opportunistic"
            ),
        },
        "rows": rows,
    }


def format_summary(results):
    lines = [
        "Diplomacy Protocol benchmark (simulated actors)",
        "cast=%d ticks=%d seed=%d"
        % (
            results["parameters"]["cast_size"],
            results["parameters"]["ticks"],
            results["parameters"]["seed"],
        ),
        "%-10s %-28s %-28s"
        % ("selfish", "treaty coop/throughput", "baseline coop/throughput"),
    ]
    for row in results["rows"]:
        lines.append(
            "%-10.2f %-28s %-28s"
            % (
                row["selfish_fraction"],
                "%.3f / %.2f"
                % (
                    row["treaty"]["cooperation_rate"],
                    row["treaty"]["throughput"],
                ),
                "%.3f / %.2f"
                % (
                    row["baseline_no_treaty"]["cooperation_rate"],
                    row["baseline_no_treaty"]["throughput"],
                ),
            )
        )
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="benchmark.py",
        description="Treaty vs no-treaty benchmark (real core runs only).",
    )
    parser.add_argument("--ticks", type=int, default=DEFAULT_TICKS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="where to write results JSON (default: bench/results.json)",
    )
    args = parser.parse_args(argv)
    if args.ticks < 1:
        parser.error("--ticks must be >= 1")  # exits 2

    core = load_core()
    if core is None:
        print(
            "error: diplomacy core package is not importable; "
            "writing nothing (results are never fabricated)",
            file=sys.stderr,
        )
        return 2

    try:
        results = run_benchmark(core, ticks=args.ticks, seed=args.seed)
    except Exception as exc:  # core present but run failed
        print("error: benchmark run failed: %s" % exc, file=sys.stderr)
        return 1

    # Write only after every run succeeded, atomically via a temp file
    # in the same directory, so a failed run leaves no partial results.
    output = args.output
    tmp = output.with_suffix(output.suffix + ".tmp")
    try:
        tmp.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        tmp.replace(output)
    except OSError as exc:
        print("error: could not write %s: %s" % (output, exc), file=sys.stderr)
        try:
            tmp.unlink()
        except OSError:
            pass
        return 1

    print(format_summary(results))
    print("wrote %s" % output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
