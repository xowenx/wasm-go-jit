"""Offline controls for the raw evidence checker. No edits to recorded files."""

import csv
import gzip
import json
from pathlib import Path
import unittest

import run
import summary
import supervise

RECORDS = Path(__file__).resolve().parent / "records"


def read(suite, job):
    return json.loads(gzip.decompress((RECORDS / suite / "raw" / (job + ".json.gz")).read_bytes()))


class EvidenceTests(unittest.TestCase):
    def test_saved_tables(self):
        for suite in ("basic", "extended", "plain"):
            with self.subTest(suite=suite):
                self.assertEqual(summary.summarize(RECORDS / suite, True), [])

    def test_changed_expected_and_result(self):
        r = read("basic", "L-Q.distinct.12.w1.1")
        sample = next(s["Check"] for s in r["stages"] if s["Stage"] == "load")
        sample["Got"] ^= 1
        sample["Want"] = sample["Got"]
        with self.assertRaisesRegex(ValueError, "expected="):
            summary.validate(r, True)

    def test_stale_code_digest(self):
        r = read("basic", "W-C.distinct.12.w1.1")
        first, second, *_ = [s["Check"] for s in r["stages"] if s["Stage"] == "load"]
        second["SHA"] = first["SHA"]
        with self.assertRaisesRegex(ValueError, "variant digest"):
            summary.validate(r, True)

    def test_cached_link_is_not_store(self):
        r = read("extended", "L-Q.concurrent.8.w1.1")
        sample = next(s for s in r["stages"] if s["Stage"] == "loaded")
        sample["Guest"]["Linked"] -= 1
        with self.assertRaisesRegex(ValueError, "compile/link"):
            summary.validate(r, True)

    def test_skipped_release(self):
        r = read("extended", "J-C.tables.64.w1.1")
        r["stages"] = [s for s in r["stages"] if s["Stage"] != "dropped-gc"]
        with self.assertRaisesRegex(ValueError, "lifecycle"):
            summary.validate(r, True)

    def test_child_process_or_tool(self):
        record = read("basic", "J-I.same.12.w1.1")
        for suffix in ('execve("x", [], []) = 0', "fork() = 128", "clone(flags=SIGCHLD) = 128"):
            with self.assertRaises(RuntimeError):
                supervise.validate_trace(record["trace"] + "\n123 " + suffix)
        for dep in ("plugin", "runtime/cgo", "cmd/compile/internal/ir", "cmd/link"):
            with self.assertRaises(ValueError):
                summary.check_deps("os\n" + dep + "\n")

    def test_rejection_point(self):
        raw = (RECORDS / "extended" / "wrong-type.json.gz").read_bytes()
        for text, changed, error in [
            ("call=0", "call=1", "location"),
            ("stage=compile", "stage=instantiate", "location"),
            ("0x3d2", "0x3d3", "validation"),
        ]:
            r = json.loads(gzip.decompress(raw))
            r["stderr"] = r["stderr"].replace(text, changed, 1)
            with self.assertRaisesRegex(ValueError, error):
                summary.validate_rejection(r, True)

    def test_recheck_first_instance(self):
        for suite, job, wrong in [
            ("basic", "L-C.reuse.12.w1.1", "guest-1"),
            ("extended", "L-C.hosts.16.w1.1", "guest-0"),
        ]:
            r = read(suite, job)
            sample = next(s["Check"] for s in r["stages"] if s["Stage"] == "recheck-first")
            sample["Name"] = wrong
            with self.assertRaisesRegex(ValueError, "first instance"):
                summary.validate(r, True)

    def test_plan_coverage(self):
        for mode in run.MODES:
            jobs = list(run.jobs(mode, "all"))
            self.assertEqual(jobs, list(run.jobs(mode, "basic")) + list(run.jobs(mode, "extended")))
            names = {(scenario, n, w, rep) for scenario, n, w, budget, rep in jobs}
            self.assertEqual(len(names), len(jobs))
            self.assertTrue(list(run.jobs(mode, "plain")))
        with (RECORDS / "plain" / "runs.csv").open() as f:
            for row in csv.DictReader(f):
                self.assertEqual(row["GuestCompile"], "")
                self.assertEqual(row["GuestLinked"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
