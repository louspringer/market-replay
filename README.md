# Market Replay

A Python library for replaying market observations as they were known at a decision time. Replay accounts for acquisition delays, incomplete bars, later enrichments, and revisions. It keeps bars from independent data feeds distinct. The library also provides deterministic indicator and options calculations over caller-supplied inputs.

## Install

From a checkout with Python 3.11 or later:

```sh
python -m pip install .
```

## Replay a synthetic minute bar

```python
from datetime import datetime, timedelta, timezone

from rdflib import URIRef

from market_replay.observations import MR, make_bar, validate_graph
from market_replay.replay import replay

cutoff = datetime(2025, 1, 6, 15, tzinfo=timezone.utc)
bars = make_bar(
    instrument=URIRef("urn:example:instrument:DEMO"),
    provider=URIRef("urn:example:feed:simulation"),
    method="one-minute bar",
    start=cutoff - timedelta(minutes=1),
    interval_seconds=60,
    acquired_at=cutoff,
    open=10, high=12, low=9, close=11, volume=50,
)
validate_graph(bars)
print([bars.value(bar, MR.close).toPython() for bar in replay(bars, cutoff)])
# [Decimal('11')]
```

Combine RDF graphs with `first + second`. Supply the real acquisition time in `acquired_at`, the request start in `requested_at` when a response may contain an unfinished bar, and the availability of later metadata in `available_at`. Replay returns observation IRIs in deterministic chronological order. It omits observations with unknown exchange time. For one provider, instrument, method and interval, the most recent eligible version wins. A conflict at the same acquisition time needs explicit revision lineage. Replay validates lineage and selection. Run `validate_graph` at the data boundary for full SHACL checks.

The [Turtle vocabulary](src/market_replay/schema/domain.ttl) and [SHACL shapes](src/market_replay/schema/domain.shacl.ttl) also support observations constructed outside Python. Supply time zone offsets on timestamps and explicit market session labels when supported by the input. The calling application controls how it obtains and stores data and which market-data terms apply.

## Analytics

`market_replay.analytics` includes moving averages, MACD and its histogram differences, stochastic MACD, Aroon, relative volume, realized volatility, implied-volatility profiles, put credit-spread arithmetic, and aggregation of position Greeks. Feed aligned series with explicit gaps and use consistent units, intervals, and session definitions. The option-spread function takes timestamped quote inputs and models net credit and maximum loss using the supplied bid, ask, and fees. It does not predict fills.

```sh
python -m unittest discover -s tests -v
```

Licensed under [Apache 2.0](LICENSE).
