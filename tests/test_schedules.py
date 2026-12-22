"""Cross-check the event simulation using simple searches through open seconds."""

from itertools import product
import unittest

from hyphalnet import compare


def expected(links, created, expires, can_wait):
    now, peak = created, 0
    departures = []
    for slots in links:
        if now not in slots:
            if not can_wait:
                return "dropped", now, None, peak, departures
            peak = 1
            now = next((s for s in slots if s > now), expires)
            if now >= expires:
                return "expired", expires, None, peak, departures
        departures.append(now)
        now += 1
        if now >= expires:
            return "expired", expires, None, peak, departures
    return "delivered", now, now - created, peak, departures


class ScheduleSweep(unittest.TestCase):
    def test_all_pairs_of_five_second_schedules(self):
        # Every slot is open or closed independently. Adjacent open slots also
        # exercise simultaneous close/open events on the same digital link.
        schedules = [tuple(t for t in range(5) if mask & (1 << t)) for mask in range(32)]
        for first, second in product(schedules, repeat=2):
            links = {"sender->relay": [[s, s + 1] for s in first],
                     "relay->destination": [[s, s + 1] for s in second]}
            for created in range(6):
                for expires in range(created + 1, 8):
                    reading = {"id": "A", "origin": "sender", "destination": "destination",
                               "created_s": created, "expires_s": expires,
                               "payload": {"synthetic": True}}
                    runs = compare({"messages": [reading], "links": links})["runs"]
                    for policy in ("immediate", "store_and_forward"):
                        events = runs[policy]["events"]
                        metrics = runs[policy]["metrics"]
                        terminal = [e for e in events if e["event"] in
                                    ("dropped", "delivered", "expired")]
                        case = (first, second, created, expires, policy)
                        self.assertEqual(len(terminal), 1, case)
                        end = terminal[0]
                        actual = (end["event"], end["time_s"], metrics["mean_delay_s"],
                                  metrics["peak_queue_size"],
                                  [e["time_s"] for e in events if e["event"] == "sent"])
                        self.assertEqual(actual, expected((first, second), created, expires,
                                                          policy == "store_and_forward"), case)
                        self.assertEqual(metrics["unique_deliveries"] + metrics["expirations"]
                                         + metrics["drops"], 1, case)
