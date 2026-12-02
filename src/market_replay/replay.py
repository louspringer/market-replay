"""Select observations eligible at a point-in-time cutoff."""

from datetime import datetime, timedelta

from rdflib.namespace import PROV, RDF

from .observations import MR


def _time(value):
    time = datetime.fromisoformat(str(value))
    if time.utcoffset() is None:
        raise ValueError("Observation timestamps require a time zone")
    return time


def _key(graph, node, terms):
    return tuple(graph.value(node, field) for field in
                 (RDF.type, terms.instrument, terms.exchangeAt, terms.intervalSeconds, terms.method, PROV.wasAttributedTo))


def replay(graph, as_of, *, terms=MR):
    """Return eligible observation IRIs ordered by exchange and acquisition time.

    Use terms for an equivalent local RDF vocabulary with the same field names.
    Validate a graph at ingestion before using it for replay.
    """
    if as_of.utcoffset() is None:
        raise ValueError("The replay cutoff requires a time zone")
    cutoff = as_of
    eligible = []
    superseded = set()
    for node, acquired in graph.subject_objects(terms.acquiredAt):
        if any(graph.value(node, predicate) is None for predicate in
               (RDF.type, PROV.wasAttributedTo, terms.instrument, terms.method)):
            raise ValueError("Observation is missing its type, provider, instrument, or method")
        exchange = graph.value(node, terms.exchangeAt)
        available = graph.value(node, terms.availableAt)
        if (exchange is None or exchange == terms.ExchangeTimeUnavailable or _time(acquired) > cutoff
                or (available is not None and _time(available) > cutoff)):
            continue
        observed_at = _time(exchange)
        interval = graph.value(node, terms.intervalSeconds)
        known_at = observed_at + timedelta(seconds=int(interval)) if interval is not None else observed_at
        requested = graph.value(node, terms.requestedAt)
        snapshot = min(_time(acquired), _time(requested)) if requested is not None else _time(acquired)
        if known_at <= snapshot:
            eligible.append((observed_at, _time(acquired), node))
            ancestor = graph.value(node, PROV.wasRevisionOf)
            lineage = {node}
            revision = node
            while ancestor is not None:
                parent_time = graph.value(ancestor, terms.acquiredAt)
                if (ancestor in lineage or parent_time is None
                        or _time(parent_time) > _time(graph.value(revision, terms.acquiredAt))
                        or _key(graph, ancestor, terms) != _key(graph, revision, terms)):
                    raise ValueError("Revision lineage is invalid")
                lineage.add(ancestor)
                revision = ancestor
                ancestor = graph.value(ancestor, PROV.wasRevisionOf)
            # Every eligible revision is evaluated independently at this cutoff.
            direct_parent = graph.value(node, PROV.wasRevisionOf)
            if direct_parent is not None:
                parent_available = graph.value(direct_parent, terms.availableAt)
                if parent_available is not None and _time(parent_available) > cutoff:
                    raise ValueError("Revision depends on evidence unavailable at the cutoff")
                superseded.add(direct_parent)
    other = []
    bars = {}
    for observed_at, acquired_at, node in sorted(eligible, reverse=True):
        if node in superseded:
            continue
        if (node, RDF.type, terms.OHLCVBar) not in graph:
            other.append((observed_at, acquired_at, node))
            continue
        key = (graph.value(node, terms.instrument), observed_at, graph.value(node, terms.intervalSeconds),
               graph.value(node, terms.method), graph.value(node, PROV.wasAttributedTo))
        previous = bars.get(key)
        if previous is None:
            bars[key] = (observed_at, acquired_at, node)
        elif previous[1] == acquired_at:
            raise ValueError("Conflicting bars at one acquisition time require explicit revision lineage")
    return tuple(node for _, _, node in sorted([*other, *bars.values()]))
