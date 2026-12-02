import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from rdflib import URIRef
from rdflib.namespace import RDF

from market_replay.observations import MR, make_bar, validate_graph
from market_replay.replay import replay

NOW = datetime(2025, 1, 6, 15, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)
INSTRUMENT = URIRef("urn:example:instrument:DEMO")
SOURCES = [URIRef("urn:example:feed:a"), URIRef("urn:example:feed:b")]


def observation(acquired=NOW, **changes):
    args = dict(instrument=INSTRUMENT, provider=SOURCES[0], method="synthetic-candle",
                start=NOW - MINUTE, acquired_at=acquired, interval_seconds=60,
                open=10, high=12, low=9, close=11, volume=50)
    args.update(changes)
    return make_bar(**args)


def bar_id(graph):
    return next(graph.subjects(RDF.type, MR.OHLCVBar))


class ReplayTests(unittest.TestCase):
    def test_packaged_shapes_validate_a_synthetic_bar(self):
        graph = observation()
        validate_graph(graph)
        self.assertEqual(graph.value(bar_id(graph), MR.close).toPython(), Decimal(11))
        with self.assertRaisesRegex(ValueError, "reported range"):
            validate_graph(observation(high=10))

    def test_late_enrichment_future_acquisition_and_open_bar_are_causal(self):
        known = observation()
        late = observation(NOW + MINUTE, start=NOW - 2 * MINUTE)
        enriched = observation(available_at=NOW + MINUTE, start=NOW - 3 * MINUTE)
        partial = observation(NOW + MINUTE, start=NOW, requested_at=NOW)
        graph = known + late + enriched + partial
        self.assertEqual(replay(graph, NOW), (bar_id(known),))
        self.assertEqual(replay(graph, NOW + MINUTE),
                         (bar_id(enriched), bar_id(late), bar_id(known)))

    def test_provider_identity_prevents_collapsing_independent_bars(self):
        first = observation()
        second = observation(provider=SOURCES[1], close=12)
        graph = first + second
        self.assertEqual(set(replay(graph, NOW)), {bar_id(first), bar_id(second)})
        self.assertEqual(replay(graph, NOW), replay(second + first, NOW))

    def test_a_revision_cannot_change_providers(self):
        parent = observation()
        revision = observation(NOW + MINUTE, provider=SOURCES[1], revises=bar_id(parent))
        graph = parent + revision
        with self.assertRaises(ValueError):
            validate_graph(graph)
        with self.assertRaises(ValueError):
            replay(graph, NOW + MINUTE)

    def test_latest_completed_bar_supersedes_only_at_its_cutoff(self):
        first = observation()
        latest = observation(NOW + MINUTE, close=12)
        graph = first + latest
        self.assertEqual(replay(graph, NOW), (bar_id(first),))
        self.assertEqual(replay(graph, NOW + MINUTE), (bar_id(latest),))
        with self.assertRaisesRegex(ValueError, "Conflicting bars"):
            replay(first + observation(close=12), NOW)

    def test_a_unique_later_bar_resolves_an_older_acquisition_conflict(self):
        first = observation()
        tied = observation(close=12)
        latest = observation(NOW + MINUTE, close=10)
        graph = first + tied + latest
        with self.assertRaisesRegex(ValueError, "Conflicting bars"):
            replay(graph, NOW)
        self.assertEqual(replay(graph, NOW + MINUTE), (bar_id(latest),))

    def test_untyped_records_cannot_pass_validation_or_enter_replay(self):
        graph = observation()
        node = bar_id(graph)
        graph.remove((node, RDF.type, None))
        with self.assertRaises(ValueError):
            validate_graph(graph)
        with self.assertRaises(ValueError):
            replay(graph, NOW)

    def test_without_acquisition_timestamp_validation_fails(self):
        graph = observation()
        graph.remove((None, MR.acquiredAt, None))
        with self.assertRaises(ValueError):
            validate_graph(graph)


if __name__ == "__main__":
    unittest.main()
