"""Tests for SPEC.md, bench/benchmark.py, and bin/diplomacy (Slice B).

The diplomacy core is Slice A's package and may not be merged on this
branch yet. Tests that need it skip cleanly when it is absent; tests of
the no-fabrication rule run precisely in that state.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BENCH = REPO_ROOT / "bench" / "benchmark.py"
RESULTS = REPO_ROOT / "bench" / "results.json"
CLI = REPO_ROOT / "bin" / "diplomacy"
SPEC = REPO_ROOT / "SPEC.md"

sys.path.insert(0, str(REPO_ROOT))
try:
    import diplomacy  # noqa: F401

    HAS_CORE = True
except Exception:
    HAS_CORE = False


def run(argv):
    return subprocess.run(
        argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )


class SpecTests(unittest.TestCase):
    def test_spec_exists_and_is_honestly_labelled(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("not an IETF", text)
        self.assertIn("simulated actors", text)
        for section in (
            "Treaty format",
            "Lifecycle",
            "Violation proofs",
            "collective enforcement",
            "Reputation dynamics",
            "False violation claims",
            "Sybil",
            "Colluding alliances",
            "Sanction griefing",
            "whitewashing",
            "Honest limits",
        ):
            self.assertIn(section, text)


class CliUsageTests(unittest.TestCase):
    def test_no_args_is_usage_error(self):
        result = run([sys.executable, str(CLI)])
        self.assertEqual(result.returncode, 2)

    def test_unknown_command_is_usage_error(self):
        result = run([sys.executable, str(CLI), "frobnicate"])
        self.assertEqual(result.returncode, 2)

    def test_help_exits_zero_and_names_commands(self):
        result = run([sys.executable, str(CLI), "--help"])
        self.assertEqual(result.returncode, 0)
        for command in ("demo", "bench", "sim"):
            self.assertIn(command, result.stdout)

    def test_bad_option_value_is_usage_error(self):
        result = run([sys.executable, str(CLI), "sim", "--ticks", "many"])
        self.assertEqual(result.returncode, 2)

    def test_cli_is_executable(self):
        mode = CLI.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "bin/diplomacy must be +x")
        self.assertTrue(os.access(CLI, os.X_OK))


@unittest.skipIf(HAS_CORE, "core present; absence behaviour not testable")
class CoreAbsentTests(unittest.TestCase):
    def test_benchmark_exits_2_and_writes_nothing(self):
        before = RESULTS.read_bytes() if RESULTS.exists() else None
        result = run([sys.executable, str(BENCH)])
        self.assertEqual(result.returncode, 2)
        after = RESULTS.read_bytes() if RESULTS.exists() else None
        self.assertEqual(before, after, "benchmark must not write results")

    def test_cli_bench_exits_2_and_writes_nothing(self):
        before = RESULTS.read_bytes() if RESULTS.exists() else None
        result = run([sys.executable, str(CLI), "bench"])
        self.assertEqual(result.returncode, 2)
        after = RESULTS.read_bytes() if RESULTS.exists() else None
        self.assertEqual(before, after)

    def test_cli_demo_and_sim_are_runtime_errors(self):
        for command in ("demo", "sim"):
            result = run([sys.executable, str(CLI), command])
            self.assertEqual(result.returncode, 1, command)


@unittest.skipUnless(HAS_CORE, "diplomacy core not merged on this branch")
class CorePresentTests(unittest.TestCase):
    def test_benchmark_writes_real_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results.json"
            result = run(
                [sys.executable, str(BENCH),
                 "--ticks", "30", "--output", str(output)]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(
            [row["selfish_fraction"] for row in data["rows"]],
            [0.0, 0.25, 0.5],
        )
        for row in data["rows"]:
            for side in ("treaty", "baseline_no_treaty"):
                metrics = row[side]
                self.assertEqual(metrics["ticks"], 30)
                self.assertEqual(metrics["actors"], 12)
                # Every recorded proof must verify.
                self.assertEqual(
                    metrics["proofs_verified"], metrics["violations"]
                )
                self.assertGreaterEqual(metrics["cooperation_rate"], 0.0)
                self.assertLessEqual(metrics["cooperation_rate"], 1.0)
            # Identical cast/seed: only treaties differ.
            self.assertGreater(row["treaty"]["treaties_active"], 0)
            self.assertEqual(row["baseline_no_treaty"]["treaties_active"], 0)
            self.assertEqual(row["baseline_no_treaty"]["violations"], 0)

    def test_benchmark_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            outputs = []
            for name in ("a.json", "b.json"):
                output = Path(tmp) / name
                result = run(
                    [sys.executable, str(BENCH),
                     "--ticks", "20", "--output", str(output)]
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                outputs.append(output.read_text(encoding="utf-8"))
            self.assertEqual(outputs[0], outputs[1])

    def test_cli_demo(self):
        result = run([sys.executable, str(CLI), "demo", "--ticks", "20"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("cooperation_rate", result.stdout)

    def test_cli_sim_prints_metrics_json(self):
        result = run([sys.executable, str(CLI), "sim", "--ticks", "20"])
        self.assertEqual(result.returncode, 0, result.stderr)
        metrics = json.loads(result.stdout)
        for key in ("ticks", "actors", "cooperation_rate", "throughput",
                    "violations", "proofs_verified"):
            self.assertIn(key, metrics)
        self.assertEqual(metrics["ticks"], 20)

    def test_cli_sim_no_treaties(self):
        result = run(
            [sys.executable, str(CLI), "sim",
             "--ticks", "20", "--no-treaties"]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        metrics = json.loads(result.stdout)
        self.assertEqual(metrics["treaties_active"], 0)
        self.assertEqual(metrics["violations"], 0)

    def test_cli_bench(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results.json"
            result = run(
                [sys.executable, str(CLI), "bench",
                 "--ticks", "20", "--output", str(output)]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(output.exists())


if __name__ == "__main__":
    unittest.main()
