"""Construct and validate provider-independent RDF observations."""

import hashlib
from datetime import timezone
from decimal import Decimal, InvalidOperation
from importlib.resources import files

from pyshacl import validate
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV, RDF, XSD

MR = Namespace("urn:market-replay:v1:")


def _stamp(moment):
    if moment.utcoffset() is None:
        raise ValueError("Timestamps require a time zone")
    return Literal(moment.astimezone(timezone.utc).isoformat(), datatype=XSD.dateTimeStamp)


def _decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("Bar prices must be finite decimal values") from None
    if not number.is_finite():
        raise ValueError("Bar prices must be finite decimal values")
    return Literal(number, datatype=XSD.decimal)


def make_bar(*, instrument, provider, method, start, interval_seconds, acquired_at,
             open, high, low, close, volume, session=MR.UnknownSession,
             requested_at=None, available_at=None, revises=None):
    """Construct one RDF bar using an explicit provider and instrument identity."""
    if not isinstance(instrument, URIRef) or not isinstance(provider, URIRef):
        raise ValueError("Instrument and provider must be RDF IRIs")
    if type(interval_seconds) is not int or interval_seconds <= 0:
        raise ValueError("Interval must be a positive integer")
    if type(volume) is not int or volume < 0:
        raise ValueError("Volume must be a nonnegative integer")
    if not isinstance(method, str) or not method.strip():
        raise ValueError("Method must describe the source measurement")
    attributes = [
        (RDF.type, MR.OHLCVBar), (MR.instrument, instrument), (PROV.wasAttributedTo, provider),
        (MR.method, Literal(method)), (MR.exchangeAt, _stamp(start)), (MR.acquiredAt, _stamp(acquired_at)),
        (MR.intervalSeconds, Literal(interval_seconds)), (MR.session, session),
        (MR.freshness, MR.UnknownFreshness), (MR.uncertainty, MR.UnreportedUncertainty),
        (MR.open, _decimal(open)), (MR.high, _decimal(high)), (MR.low, _decimal(low)),
        (MR.close, _decimal(close)), (MR.volume, Literal(volume)),
    ]
    if requested_at is not None:
        attributes.append((MR.requestedAt, _stamp(requested_at)))
    if available_at is not None:
        attributes.append((MR.availableAt, _stamp(available_at)))
    if revises is not None:
        attributes.append((PROV.wasRevisionOf, revises))

    digest = hashlib.sha256("\n".join(sorted(f"{p.n3()} {v.n3()}" for p, v in attributes)).encode())
    subject = URIRef("urn:market-replay:observation:" + digest.hexdigest())
    graph = Graph()
    graph.bind("mr", MR)
    graph.add((instrument, RDF.type, MR.Instrument))
    graph.add((provider, RDF.type, MR.MarketDataProvider))
    for predicate, value in attributes:
        graph.add((subject, predicate, value))
    return graph


def validate_graph(graph):
    """Validate a graph with the packaged observation shapes."""
    schema = files(__package__).joinpath("schema")
    vocabulary = Graph().parse(data=schema.joinpath("domain.ttl").read_text(encoding="utf-8"), format="turtle")
    shapes = Graph().parse(data=schema.joinpath("domain.shacl.ttl").read_text(encoding="utf-8"), format="turtle")
    conforms, _, report = validate(vocabulary + graph, shacl_graph=shapes)
    if not conforms:
        raise ValueError(str(report))
