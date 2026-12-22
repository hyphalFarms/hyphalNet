# hyphalNet

**Distributed systems** · Hyphal Farms · Dylan Todd

Imagine a sensor in South Texas that records an event while its uplink is down. By the time a connection returns, some readings are still useful and others have expired.

**Which messages should a station hold, forward or discard?**

## First network

Three virtual stations exchange timestamped observations through a relay. Local events stand in for future fungal sensors. A conventional digital link carries messages between sites.

| Scenario | Expected behavior |
| --- | --- |
| Connected | A fresh reading arrives once |
| Interrupted | The relay holds the message until the next contact |
| Expired | A stale reading stays out of the destination inbox |
| Repeated | Duplicate copies produce one visible event |

The first comparison measures delivery success, delay, expired messages and peak queue size with and without local storage.

## Where this leads

A future station could read a real sensor or replay a recorded trace. Connecting separately grown local networks would let participants compare observations across distance while keeping the biological and digital portions of each trip explicit.

The first model uses simulated events. Its scope is the software between stations.

## Project status

Design stage. This README defines the first milestone. No implementation or results have been released here yet.

## References

- [IETF · Bundle Protocol Version 7, background on intermittent networks](https://www.rfc-editor.org/rfc/rfc9171.html)
- [Cai et al. · An example of a local fungal sensing device](https://pmc.ncbi.nlm.nih.gov/articles/PMC13321069/)
