"""Private catalogue metadata held only while a returned medium is staged."""

import json

from oldaplib.src.archive_domain import values
from oldaplib.src.archive_policy import canonical_iri
from oldaplib.src.archive_repository import RECEIPT_GRAPH, _conflict, _digest
from oldaplib.src.helpers.oldaperror import OldapErrorValue
from oldaplib.src.resource_transaction import resource_query
from oldaplib.src.xsd.dating import Dating, DatePrecision, OldapCalendar
from oldaplib.src.xsd.iri import Iri

DRAFT = "<urn:oldap:archive:return-draft>"


def _draft_subject(instance, policy):
    return (
        "<urn:oldap:archive:draft:"
        + _digest(
            [
                str(policy.project.projectShortName),
                canonical_iri(policy.context, instance.iri),
            ]
        )
        + ">"
    )


def clear_return_draft(instance, policy):
    """Remove the private snapshot within a successful delete or recataloguing transaction."""
    policy.connection.transaction_update(
        f"DELETE WHERE {{ GRAPH <{RECEIPT_GRAPH}> {{ {_draft_subject(instance, policy)} {DRAFT} ?draft }} }}"
    )


def _draft_value(value):
    if isinstance(value, Dating):
        data = value._as_dict()
        result = {key: data[key] for key in ("dateStart", "dateEnd")}
        for key in ("datePrecision", "inCalendar"):
            if key in data:
                result[key] = data[key].name
        for key in ("iri", "verbatimDate"):
            if key in data:
                result[key] = str(data[key])
        if data.get("before"):
            result["before"] = sorted(
                str(item.iri) for item in data["before"] if item.iri
            )
        return result
    return str(value)


def _metadata(instance, policy):
    """Snapshot descriptive fields independently of the target class's permitted shape."""
    result = {}
    preserved = instance.factory.createObjectInstance(
        "shared:MediaObject"
    ).resolved_properties()
    for key, prop in instance.resolved_properties().items():
        name = str(key)
        if (
            key in preserved
            or name.startswith("oldap:")
            or getattr(prop, "inversePath", None)
            or (
                policy.publication
                and canonical_iri(policy.context, key)
                == policy.publication["statusPropertyIri"]
            )
        ):
            continue
        records = [_draft_value(value) for value in values(instance, name)]
        if records:
            result[name] = sorted(
                records, key=lambda val: json.dumps(val, sort_keys=True)
            )
    return result


def _node_states(policy, iris):
    """Fingerprint existing RDF subjects so restoration cannot merge a stale node into other data."""
    if not iris:
        return {}
    terms = " ".join(Iri(iri).toRdf for iri in iris)
    query = (
        policy.context.sparql_context
        + f"""SELECT ?s ?p ?o WHERE {{
        VALUES ?s {{ {terms} }} GRAPH {policy.project.projectShortName}:data {{ ?s ?p ?o }}
    }} ORDER BY ?s ?p ?o"""
    )
    triples = {}
    for row in resource_query(policy.connection, query)["results"]["bindings"]:
        triples.setdefault(row["s"]["value"], []).append([row["p"], row["o"]])
    return {iri: _digest(items) for iri, items in triples.items()}


def capture_return_draft(instance, policy):
    """Store editor fields plus privately held normalized Dating graphs for exact restoration."""
    nodes = {}

    def remember(date):
        iri = canonical_iri(policy.context, date.iri or Iri())
        if iri not in nodes:
            nodes[iri] = {
                "start": date._normalizedStart.isoformat(),
                "end": date._normalizedEnd.isoformat(),
                "verbatim": date._verbatimDate,
                "precision": date._datePrecision.name,
                "calendar": date._inCalendar.name,
            }
            nodes[iri]["before"] = sorted(
                remember(child) for child in date._beforeDating
            )
        return iri

    fields = _metadata(instance, policy)
    dating_fields = {}
    for key in fields:
        roots = [remember(v) for v in values(instance, key) if isinstance(v, Dating)]
        if roots:
            dating_fields[key] = roots
    return {
        "properties": fields,
        "datingFields": dating_fields,
        "nodes": nodes,
        "states": _node_states(policy, nodes),
    }


def read_return_draft(instance, policy):
    """Read internal snapshot of this identity after the caller verifies class and access."""
    query = f"SELECT ?draft WHERE {{ GRAPH <{RECEIPT_GRAPH}> {{ {_draft_subject(instance, policy)} {DRAFT} ?draft }} }}"
    rows = resource_query(policy.connection, query)["results"]["bindings"]
    return json.loads(rows[0]["draft"]["value"]) if rows else {}


def restore_requested_fields(source, target, properties, policy):
    """Resolve explicit unchanged-field markers only for trusted source metadata.

    The caller has validated the staging source, its DELETE right and the target
    catalogue class. Normal transform validation still checks property types,
    cardinalities, publication, permissions and preserved base properties.
    """
    markers = [
        key
        for key, value in properties.items()
        if isinstance(value, dict)
        and set(value) == {"useReturnedValue"}
        and value["useReturnedValue"] is True
    ]
    if not markers:
        return properties
    snapshot = read_return_draft(source, policy)
    restored = dict(properties)
    allowed = {str(prop) for prop in target.resolved_properties()}
    saved = snapshot.get("properties", {})
    dates = snapshot.get("datingFields", {})
    seen = {}

    def hydrate(iri):
        if iri not in seen:
            data = snapshot["nodes"][iri]
            seen[iri] = Dating._from_storage(
                data["start"],
                data["end"],
                data["verbatim"],
                datePrecision=DatePrecision[data["precision"]],
                inCalendar=OldapCalendar[data["calendar"]],
                iri=Iri(iri),
                before={hydrate(child) for child in data["before"]},
            )
        return seen[iri]

    for key in markers:
        if key not in saved or key not in allowed:
            raise OldapErrorValue("This property has no restorable catalogue value.")
        restored[key] = (
            [hydrate(iri) for iri in dates[key]] if key in dates else saved[key]
        )
    for iri, state in _node_states(policy, seen).items():
        if state != snapshot["states"].get(iri):
            raise _conflict(
                "STALE_REVIEW",
                "A saved Dating node has changed since returning the medium.",
            )
    return restored
