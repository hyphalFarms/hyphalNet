"""Compare two forwarding policies on one synthetic, two-hop digital route."""

import argparse
from collections import Counter
from copy import deepcopy
from heapq import heappop, heappush
from itertools import count, zip_longest
import json
from pathlib import Path
from statistics import mean

NEXT = {"sender": "relay", "relay": "destination"}
LINK = {src: f"{src}->{dst}" for src, dst in NEXT.items()}
ORDER = ("expire", "close", "open", "arrive", "create")
POLICIES = ("immediate", "store_and_forward")
DEFAULT = Path(__file__).resolve().parent / "examples" / "interrupted.json"
FORMAT = "hyphalNet/v1"
HOP_SECONDS = 1


def is_time(value):
    return type(value) is int and value >= 0


def validate(scene):
    """Validate the fixed route and reject ambiguous inputs before either run."""
    if not isinstance(scene, dict) or set(scene) - {"links", "messages", "duplicate_arrivals"}:
        raise ValueError("expected a scenario with links, messages and optional duplicate_arrivals")
    links = scene.get("links")
    if not isinstance(links, dict) or set(links) != set(LINK.values()):
        raise ValueError("provide schedules for sender->relay and relay->destination")
    for link, windows in links.items():
        if not isinstance(windows, list):
            raise ValueError(f"{link} requires a list of windows")
        last_end = 0
        for window in windows:
            if (not isinstance(window, list) or len(window) != 2
                    or not all(map(is_time, window)) or not last_end <= window[0] < window[1]):
                raise ValueError(f"{link} needs ordered, non-overlapping [start, end) windows")
            last_end = window[1]

    if not isinstance(scene.get("messages"), list):
        raise ValueError("messages must be a list")
    ids = set()
    for message in scene["messages"]:
        if not isinstance(message, dict):
            raise ValueError("each message must be an object")
        mid = message.get("id")
        if not isinstance(mid, str) or not mid.strip() or mid in ids:
            raise ValueError("each message needs a unique, nonempty string id")
        ids.add(mid)
        if message.get("origin") != "sender" or message.get("destination") != "destination":
            raise ValueError(f"{mid} must travel from sender to destination")
        start, end = message.get("created_s"), message.get("expires_s")
        if not (is_time(start) and is_time(end) and start < end):
            raise ValueError(f"{mid} requires integers 0 <= created_s < expires_s")
        payload = message.get("payload")
        if not isinstance(payload, dict) or payload.get("synthetic") is not True:
            raise ValueError(f"{mid} requires a payload with synthetic set to true")

    copies = scene.get("duplicate_arrivals", [])
    if not isinstance(copies, list):
        raise ValueError("duplicate_arrivals must be a list")
    for copy in copies:
        if (not isinstance(copy, dict) or set(copy) != {"id", "station"}
                or not isinstance(copy["id"], str) or copy["id"] not in ids
                or copy["station"] not in NEXT.values()):
            raise ValueError("each duplicate needs a known id and a receiving station")


def simulate(scene, *, store):
    """Run on virtual seconds. Only messages waiting for contact occupy queues."""
    messages = {m["id"]: m for m in scene["messages"]}
    extras = Counter((d["id"], d["station"]) for d in scene.get("duplicate_arrivals", []))
    agenda, serial = [], count()
    events, inbox = [], []
    online = set()
    waiting = {src: {} for src in NEXT}  # Insertion order gives FIFO and fast expiry.
    seen = {dst: set() for dst in NEXT.values()}
    location = {}  # Active ID -> waiting station or in-flight digital link.

    def schedule(t, kind, site, mid=None):
        heappush(agenda, (t, ORDER.index(kind), next(serial), site, mid))

    def record(kind, where, mid=None, **details):
        event = {"time_s": now, "event": kind}
        event["link" if where in LINK.values() else "station"] = where
        if mid is not None:
            event["id"] = mid
        event.update(details)
        event["queue_size"] = sum(map(len, waiting.values()))
        events.append(event)

    def forward(src, mid):
        link, dst = LINK[src], NEXT[src]
        if src in online:
            location[mid] = link
            record("sent", link, mid)
            for _ in range(1 + extras[mid, dst]):
                schedule(now + HOP_SECONDS, "arrive", dst, mid)
        elif store:
            waiting[src][mid] = None
            location[mid] = src
            record("queued", src, mid)
        else:
            location.pop(mid, None)
            record("dropped", src, mid, reason="no_contact")

    for src, link in LINK.items():
        for start, end in scene["links"][link]:
            schedule(start, "open", src)
            schedule(end, "close", src)
    for mid, m in messages.items():
        schedule(m["created_s"], "create", m["origin"], mid)
        schedule(m["expires_s"], "expire", None, mid)

    while agenda:
        now, priority, _, site, mid = heappop(agenda)
        kind = ORDER[priority]
        if kind == "expire":
            where = location.pop(mid, None)
            if where is not None:  # Delivered and dropped IDs are already terminal.
                if where in waiting:
                    del waiting[where][mid]
                record("expired", where, mid)
        elif kind == "close":
            online.remove(site)
            record("contact_closed", LINK[site])
        elif kind == "open":
            online.add(site)
            record("contact_opened", LINK[site])
            for queued in list(waiting[site]):
                del waiting[site][queued]
                forward(site, queued)
        elif kind == "arrive":
            if now >= messages[mid]["expires_s"]:
                continue  # The deadline already retired the in-flight message.
            if mid in seen[site]:
                record("duplicate_suppressed", site, mid)
                continue
            seen[site].add(mid)
            record("arrived", site, mid)
            if site == messages[mid]["destination"]:
                del location[mid]
                inbox.append(deepcopy(messages[mid]))
                record("delivered", site, mid, delay_s=now - messages[mid]["created_s"])
            else:
                forward(site, mid)
        else:
            record("created", site, mid)
            forward(site, mid)

    counts = Counter(e["event"] for e in events)
    delays = {e["id"]: e["delay_s"] for e in events if e["event"] == "delivered"}
    metrics = {
        "unique_deliveries": len(delays),
        "delay_s_by_id": delays,
        "mean_delay_s": mean(delays.values()) if delays else None,
        "expirations": counts["expired"],
        "drops": counts["dropped"],
        "duplicates_suppressed": counts["duplicate_suppressed"],
        "peak_queue_size": max((e["queue_size"] for e in events), default=0),
    }
    return {"metrics": metrics, "inbox": inbox, "events": events}


def compare(scenario):
    """Replay one input with fresh state per policy and retain it in the report."""
    scene = deepcopy(scenario)
    validate(scene)
    return {
        "format": FORMAT,
        "model": {
            "sensor_data": "synthetic",
            "transport": "digital",
            "hop_duration_s": HOP_SECONDS,
            "contact_window": "[start, end)",
            "message_validity": "[created_s, expires_s)",
            "event_order": list(ORDER),
            "tie_break": "insertion order",
        },
        "scenario": scene,
        "runs": {p: simulate(scene, store=(p == "store_and_forward")) for p in POLICIES},
    }


def describe(event):
    kind = event["event"]
    if kind in ("contact_opened", "contact_closed"):
        return event["link"] + (" opens" if kind == "contact_opened" else " closes")
    mid = event["id"]
    where = event.get("station") or event["link"]
    if kind == "sent":
        return f"{mid} sent via {where}"
    if kind == "queued":
        return f"{mid} queued at {where} (total {event['queue_size']})"
    if kind == "dropped":
        return f"{mid} dropped at {where} (no contact)"
    if kind == "delivered":
        return f"{mid} delivered in {event['delay_s']} s"
    if kind == "duplicate_suppressed":
        return f"{mid} duplicate suppressed at {where}"
    return f"{mid} {kind} at {where}"


def show(report):
    """Print a comparison with both timelines aligned by virtual second."""
    columns = []
    total = len(report["scenario"]["messages"])
    for name in POLICIES:
        run = report["runs"][name]
        timeline = {}
        for event in run["events"]:
            timeline.setdefault(event["time_s"], []).append(describe(event))
        m = run["metrics"]
        delay = m["mean_delay_s"]
        stats = [
            f"{m['unique_deliveries']}/{total}",
            f"{delay:g} s" if delay is not None else "n/a",
            m["expirations"], m["drops"], m["duplicates_suppressed"], m["peak_queue_size"],
        ]
        columns.append((timeline, stats))

    (left, a), (right, b) = columns
    print(f"hyphalNet | Synthetic readings | Two digital hops | {HOP_SECONDS} s per hop")
    print("Route: sender -> relay -> destination\n")
    times = sorted(left.keys() | right.keys())
    time_width = max(9, len(str(times[-1])) + 4) if times else 9
    width = max([35] + [len(row) for rows in left.values() for row in rows])
    print(f"{'Time':<{time_width}}{'Immediate':<{width}}  Store-and-forward")
    for t in times:
        label = f"{t} s"
        for x, y in zip_longest(left.get(t, []), right.get(t, []), fillvalue=""):
            print(f"{label:<{time_width}}{x:<{width}}  {y}".rstrip())
            label = ""
    print(f"\n{'Metric':<25}{'Immediate':>12}{'Store-and-forward':>22}")
    labels = ("Unique deliveries", "Mean end-to-end delay", "Expirations",
              "No-contact drops", "Duplicates suppressed", "Peak queue size")
    for label, x, y in zip(labels, a, b):
        print(f"{label:<25}{x:>12}{y:>22}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?", default=DEFAULT,
                        help="scenario or exported log (default: interrupted example)")
    parser.add_argument("-o", "--out", type=Path, help="write a replayable JSON report")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("format") == FORMAT:
            data = data.get("scenario")  # Recompute results from the inputs alone.
        report = compare(data)
        if args.out:
            if args.out.exists() and args.out.samefile(args.input):
                parser.error("choose a different output path to preserve the input")
            encoded = json.dumps(report, indent=2, allow_nan=False) + "\n"
            args.out.write_text(encoded, encoding="utf-8", newline="\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    show(report)


if __name__ == "__main__":
    main()
