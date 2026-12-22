# hyphalNet

Model intermittent communication between local fungal sensing stations linked by conventional digital networks.

**Hyphal Farms · Dylan Todd** | Distributed systems | Local Python simulator

A station in South Texas has two readings to send. Its uplink closes five seconds before the relay can reach the destination. Which readings will still be useful when the second link opens?

In the included example, **the relay delivers A at 9 s** after holding it for 7 s. Reading B expires at 8 s, just as the link opens. Immediate forwarding loses both readings.

## Run locally

Use Python 3.10 or newer. The simulator uses only the standard library and runs offline. From the extracted `hyphalNet` directory, run

```sh
python hyphalnet.py --out run.json
python -m unittest -v
```

Use `py` on Windows or `python3` on macOS or Linux if needed. Omit `--out` to print the timeline and metrics without writing a file. An output path replaces any existing file at that path, except the input itself.

The [scenario](examples/interrupted.json) and [example log](examples/hyphalNet-interrupted.json) are included. To replay an export, run `python hyphalnet.py run.json --out replay.json`. Replay reads only the saved scenario and computes both runs again.

## Two digital hops

The sender generates **synthetic** temperature readings. Both transfers are simulated digital links. No sensor hardware, living network, broker, external service or sibling repository participates.

| Digital hop | Departure window | Transit time |
| --- | --- | --- |
| Sender → relay | 0 ≤ t < 3 s | 1 s |
| Relay → destination | 8 ≤ t < 11 s | 1 s |

Both policies use the same readings, contact schedules and duplicate rule, each with fresh state. **Immediate forwarding** sends on an open link or drops the message at once. **Store-and-forward** waits in a first-in, first-out queue at the sender or relay when the next link is closed.

### Event timeline

| Virtual time | Immediate forwarding | Store-and-forward |
| ---: | --- | --- |
| 0 s | The first link opens. The sender sends A. | Same |
| 1 s | The relay drops A. It suppresses a duplicate. The sender sends B. | The relay queues A. It suppresses a duplicate. The sender sends B. |
| 2 s | The relay drops B. | The relay queues B. Two readings are waiting. |
| 3 s | The first link closes. | Same |
| 8 s | The second link opens. Both readings are gone. | B expires. The second link opens and the relay sends A. |
| 9 s | The inbox is empty. | The destination receives A once. |
| 11 s | The second link closes. | Same |

### Results

| Metric | Immediate | Store-and-forward |
| --- | ---: | ---: |
| Unique deliveries | 0 of 2 | 1 of 2 |
| Mean end-to-end delay | No deliveries | 9 s |
| Expirations | 0 | 1 |
| No-contact drops | 2 | 0 |
| Duplicate arrivals suppressed | 1 | 1 |
| Peak queued messages | 0 | 2 |

Delay runs from creation to first delivery. A spent one second on each digital hop and seven seconds at the relay. The mean includes delivered IDs only and is `null` for an empty inbox. Peak queue size is the largest combined number waiting at the sender and relay after any event. It excludes messages in transit, delivered messages and the simulator's own event list.

Each original message is delivered, dropped or expired exactly once. The duplicate count tracks extra arrivals separately. A drop at a closed link is final, so it cannot also become an expiration later.

## Change the experiment

Copy `examples/interrupted.json` to `trial.json`, edit it, then run `python hyphalnet.py trial.json --out trial-log.json`.

- For a connected control, change the second schedule to `[[0, 11]]`. Both policies deliver both readings in 2 s each.
- To isolate the deadline rule, change only B's `expires_s` in the original scenario. At 9 s it expires in transit. At 10 s it reaches the inbox at 9 s.
- To model a complete outage, use an empty list for a link. The clock jumps directly to the next event, including deadlines after the final contact.

### Input and log format

- `links` maps `sender->relay` and `relay->destination` to ordered, non-overlapping `[start, end]` pairs. The start is inclusive and the end is exclusive. A hop that departs in the last open second may finish at closing time.
- Each entry in `messages` has a unique string `id`, fixed `origin` of `sender`, fixed `destination` of `destination`, integer `created_s` and `expires_s`, and a `payload` object with `"synthetic": true`. All times are nonnegative virtual seconds. A message is valid while `created_s <= t < expires_s`.
- Each optional `duplicate_arrivals` entry requests one extra copy of an ID at the named receiving station at the same instant as its arrival. Copies only appear if that hop succeeds. Each receiver remembers IDs for the run and acts on the first valid arrival once.
- The JSON log contains `format`, `model`, `scenario` and `runs`. Each of `runs.immediate` and `runs.store_and_forward` contains `metrics`, the destination `inbox` with full messages, and ordered `events`. Look up per-message delays in `metrics.delay_s_by_id`. Events include virtual time, station or digital link, and the combined waiting count after the event.

### Simultaneous events

At each virtual second the simulator processes these phases in order.

1. Expire active messages, including those in transit.
2. Close contacts.
3. Open contacts and send each opening link's waiting messages in queue order.
4. Process arrivals, suppress duplicates, and immediately deliver, forward, queue or drop.
5. Create readings in input order and immediately try the first hop.

Ties within a phase follow event insertion order. Contacts are scheduled in route order. A deadline always wins over an opening or arrival at the same second. The simulator assumes unlimited queue space and parallel transfers. It models neither bandwidth contention nor persistence across restarts.

## Verification

The offline tests cover connected and disjoint contacts, same-second deadlines, both receiving stations, queue order and size, empty schedules, invalid inputs, and byte-for-byte log replay. A separate check enumerates all 32 possible five-second schedules for each link and 27 creation/deadline pairs. It compares both policies against a direct search of open seconds, for 55,296 single-message runs.

## Scope and references

- [RFC 9171, Bundle Protocol Version 7](https://www.rfc-editor.org/rfc/rfc9171.html) motivates scheduled contact, retention and finite lifetimes. Section 5.5 describes expiration when age exceeds lifetime. This simulator deliberately expires at equality. It implements no BPv7 wire format and makes no compliance claim.
- [Cai et al., Mycoelectronics](https://pmc.ncbi.nlm.nih.gov/articles/PMC13321069/) gives context for a possible local sensor. The example uses no measurements from the paper. A future station could replay a recorded trace while keeping the digital hops explicit.
