"""Small hand-checkable traces plus a complete CLI round trip."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from hyphalnet import compare, DEFAULT

FIRST = "sender->relay"
SECOND = "relay->destination"
EXAMPLE = DEFAULT.with_name("hyphalNet-interrupted.json")


def message(mid="A", created=0, expires=10):
    return {
        "id": mid, "origin": "sender", "destination": "destination",
        "created_s": created, "expires_s": expires,
        "payload": {"synthetic": True, "temperature_c": 27.5},
    }


def scenario(*messages, first=None, second=None, duplicates=()):
    return {
        "messages": list(messages),
        "links": {
            FIRST: [[0, 10]] if first is None else first,
            SECOND: [[0, 10]] if second is None else second,
        },
        "duplicate_arrivals": [{"id": mid, "station": site} for mid, site in duplicates],
    }


def runs(scene):
    result = compare(scene)["runs"]
    return result["immediate"], result["store_and_forward"]


def events(run, kind):
    return [e for e in run["events"] if e["event"] == kind]


class ForwardingTests(unittest.TestCase):
    def test_connected_delivers_unchanged_after_two_digital_hops(self):
        reading = message(created=3)
        immediate, stored = runs(scenario(reading))
        self.assertEqual(immediate, stored)
        self.assertEqual(stored["inbox"], [reading])
        self.assertEqual([(e["time_s"], e["link"]) for e in events(stored, "sent")],
                         [(3, FIRST), (4, SECOND)])
        self.assertEqual(events(stored, "delivered")[0]["time_s"], 5)
        self.assertEqual(stored["metrics"], {
            "unique_deliveries": 1, "delay_s_by_id": {"A": 2}, "mean_delay_s": 2,
            "expirations": 0, "drops": 0, "duplicates_suppressed": 0, "peak_queue_size": 0,
        })

    def test_disjoint_windows_and_finish_at_contact_close(self):
        immediate, stored = runs(scenario(message(), first=[[0, 1]], second=[[5, 6]]))
        self.assertEqual(immediate["inbox"], [])
        self.assertIsNone(immediate["metrics"]["mean_delay_s"])
        self.assertEqual(immediate["metrics"]["drops"], 1)
        self.assertEqual(immediate["metrics"]["expirations"], 0)
        self.assertEqual(events(immediate, "dropped")[0]["station"], "relay")
        self.assertEqual(stored["metrics"]["delay_s_by_id"], {"A": 6})
        self.assertEqual(stored["metrics"]["peak_queue_size"], 1)
        self.assertEqual([e["time_s"] for e in events(stored, "sent")], [0, 5])

    def test_duplicate_arrivals_at_both_receivers(self):
        copies = [("A", "relay"), ("A", "destination"), ("A", "destination")]
        for run in runs(scenario(message(), duplicates=copies)):
            self.assertEqual(run["inbox"], [message()])
            self.assertEqual(len(events(run, "sent")), 2)
            self.assertEqual(len(events(run, "delivered")), 1)
            self.assertEqual(run["metrics"]["duplicates_suppressed"], 3)
            self.assertEqual(run["metrics"]["unique_deliveries"], 1)

    def test_arrival_exactly_at_deadline_expires_in_flight(self):
        for deadline, link in [(1, FIRST), (2, SECOND)]:
            with self.subTest(deadline=deadline):
                for run in runs(scenario(message(expires=deadline))):
                    self.assertEqual(run["inbox"], [])
                    self.assertEqual(run["metrics"]["expirations"], 1)
                    self.assertEqual(events(run, "expired")[0]["link"], link)
                    self.assertEqual([e["event"] for e in run["events"]
                                      if e["time_s"] == deadline], ["expired"])

    def test_deadline_beats_reopening_before_queue_flush(self):
        scene = scenario(message(expires=5), message("B", expires=7), second=[[5, 6]])
        _, stored = runs(scene)
        at_five = [(e["event"], e.get("id")) for e in stored["events"] if e["time_s"] == 5]
        self.assertEqual(at_five, [("expired", "A"), ("contact_opened", None), ("sent", "B")])
        self.assertEqual(stored["metrics"]["delay_s_by_id"], {"B": 6})
        self.assertEqual(stored["metrics"]["peak_queue_size"], 2)

    def test_fifo_across_tied_openings_arrivals_and_creations(self):
        scene = scenario(message("Z"), message("A"), message("B", 2), message("C", 3),
                         first=[[0, 2], [2, 4]], second=[[3, 6]])
        _, stored = runs(scene)
        self.assertEqual([m["id"] for m in stored["inbox"]], ["Z", "A", "B", "C"])
        self.assertEqual(stored["metrics"]["delay_s_by_id"], {"Z": 4, "A": 4, "B": 2, "C": 2})
        self.assertEqual(stored["metrics"]["mean_delay_s"], 3)
        self.assertEqual([e["event"] for e in stored["events"] if e["time_s"] == 3],
                         ["contact_opened", "sent", "sent", "arrived", "sent", "created", "sent"])

    def test_queue_peak_spans_both_stations(self):
        scene = scenario(message(), message("B", 1), first=[[0, 1], [4, 5]], second=[[6, 7]])
        immediate, stored = runs(scene)
        self.assertEqual(immediate["metrics"]["drops"], 2)
        self.assertEqual([e["station"] for e in events(stored, "queued")],
                         ["relay", "sender", "relay"])
        self.assertEqual(stored["metrics"]["peak_queue_size"], 2)
        self.assertEqual(stored["metrics"]["mean_delay_s"], 6.5)

    def test_never_connected_and_very_large_virtual_time(self):
        deadline = 10**12
        immediate, stored = runs(scenario(message(expires=deadline), first=[], second=[]))
        self.assertEqual(immediate["metrics"]["drops"], 1)
        self.assertEqual(stored["metrics"]["expirations"], 1)
        self.assertEqual(stored["events"][-1]["time_s"], deadline)
        self.assertEqual(stored["events"][-1]["queue_size"], 0)
        self.assertEqual(len(stored["events"]), 3)

    def test_no_messages(self):
        for run in runs(scenario(first=[], second=[])):
            self.assertEqual(run["events"], [])
            self.assertEqual(run["metrics"]["peak_queue_size"], 0)
            self.assertIsNone(run["metrics"]["mean_delay_s"])

    def test_invalid_inputs(self):
        for bad in [
            scenario(message(), message()), scenario(message(expires=0)),
            scenario(message(created=True)), scenario(message(created=-1)),
            scenario(message(expires=0.5)), scenario(dict(message(), origin="relay")),
            scenario(dict(message(), payload={"synthetic": False})),
            scenario(message(), first=[[1, 1]]), scenario(message(), second=[[1, 4], [3, 6]]),
            scenario(message(), duplicates=[("unknown", "relay")]),
            scenario(message(), duplicates=[("A", "sender")]),
            {"messages": [], "links": {FIRST: []}},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                compare(bad)

    def test_example_is_reproducible_and_inputs_stay_unchanged(self):
        scene = json.loads(DEFAULT.read_text(encoding="utf-8"))
        original = deepcopy(scene)
        report = compare(scene)
        self.assertEqual(scene, original)
        self.assertEqual(report, compare(scene))
        self.assertEqual(report, json.loads(EXAMPLE.read_text(encoding="utf-8")))
        quick, stored = runs(scene)
        self.assertEqual(quick["metrics"]["duplicates_suppressed"], 1)
        self.assertEqual(stored["metrics"]["duplicates_suppressed"], 1)
        self.assertEqual(stored["inbox"], [scene["messages"][0]])
        self.assertEqual(stored["metrics"]["delay_s_by_id"], {"A": 9})
        self.assertEqual(stored["metrics"]["expirations"], 1)


class CommandTests(unittest.TestCase):
    def cli(self, cwd, *args, seed="1"):
        script = DEFAULT.parents[1] / "hyphalnet.py"
        return subprocess.run([sys.executable, "-B", str(script), *args], cwd=cwd,
                              env=dict(os.environ, PYTHONHASHSEED=seed),
                              capture_output=True, text=True, timeout=10)

    def test_export_and_replay_from_other_working_directory(self):
        with TemporaryDirectory() as cwd:
            saved = Path(cwd, "first.json")
            replay = Path(cwd, "replay.json")
            first = self.cli(cwd, "--out", saved)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("A delivered in 9 s", first.stdout)
            self.assertIn("B expired at relay", first.stdout)
            self.assertEqual(json.loads(saved.read_bytes()), json.loads(EXAMPLE.read_bytes()))
            data = json.loads(saved.read_bytes())
            data["runs"] = {}  # Replay must reconstruct results from the original input.
            altered = Path(cwd, "inputs-only.json")
            altered.write_text(json.dumps(data), encoding="utf-8")
            second = self.cli(cwd, altered, "-o", replay, seed="99")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(second.stdout, first.stdout)
            self.assertEqual(replay.read_bytes(), saved.read_bytes())

    def test_refuse_to_overwrite_input(self):
        with TemporaryDirectory() as cwd:
            source = Path(cwd, "scenario.json")
            source.write_bytes(DEFAULT.read_bytes())
            proc = self.cli(cwd, source, "--out", source)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("preserve the input", proc.stderr)
            self.assertEqual(source.read_bytes(), DEFAULT.read_bytes())


if __name__ == "__main__":
    unittest.main()
