"""Review and atomically return catalogue media to a private staging folder.

The reviewed operation keeps binary identity, replaces archive grants with the
destination organisation grant, and keeps catalogue metadata in a private draft.
Generic transforms and deletes cannot invoke this exception.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import re

from rdflib import Literal

from oldaplib.src.archive_domain import (
    AREA,
    FOLDER_PARENT,
    MEDIA,
    REFERENCE,
    audit_command,
    is_a,
    reference_command,
    single,
    values,
)
from oldaplib.src.archive_policy import ArchiveConflict, canonical_iri
from oldaplib.src.archive_repository import (
    ArchiveRepository,
    RECEIPT_GRAPH,
    _conflict,
    _digest,
)
from oldaplib.src.enums.datapermissions import DataPermission as DP
from oldaplib.src.helpers.oldaperror import (
    OldapErrorNoPermission,
    OldapErrorNotFound,
    OldapErrorValue,
)
from oldaplib.src.helpers.reification import transform_annotation_reason
from oldaplib.src.resource_transaction import resource_query, resource_transaction
from oldaplib.src.staging_folder_tree import StagingFolderTree
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_anyuri import Xsd_anyURI
from oldaplib.src.xsd.xsd_qname import Xsd_QName

from oldaplib.src.archive_return_draft import (
    DRAFT,
    _draft_subject,
    capture_return_draft,
    clear_return_draft,
    read_return_draft,
)

STAGED = "shared:StagingMediaObject"
BASE = "shared:MediaObject"
_reviewed_source = ContextVar("archive_return_source", default=None)


def is_reviewed_return(instance, args, kwargs):
    """Bind the guard exception to the exact in-memory instance and transition."""
    return (
        _reviewed_source.get() is instance
        and (args[0] if args else kwargs.get("target_class")) == STAGED
        and kwargs.get("preserve_class") == BASE
        and kwargs.get("link_from_iri") is None
    )


def _iri(value):
    if (
        not isinstance(value, str)
        or len(value) > 2048
        or not re.fullmatch(r'(?:https?://|urn:)[^\s<>"{}|\\^`]+', value)
    ):
        raise OldapErrorValue("An absolute resource IRI is required.")
    return Iri(Xsd_anyURI(value))


def _fields(body, expected):
    if not isinstance(body, dict) or set(body) != expected:
        raise OldapErrorValue("Unexpected archive return request fields.")


@dataclass
class _Target:
    folder: object
    area: object
    label: str
    grants: dict


@dataclass
class _Review:
    medium: object
    references: dict = field(default_factory=dict)
    placements: dict = field(default_factory=dict)
    targets: dict = field(default_factory=dict)
    blockers: list = field(default_factory=list)
    hidden: bool = False


class ArchiveReturn:
    """Permission-filtered preview, idempotent apply, and private draft reads."""

    def __init__(self, connection, project):
        self.repo = ArchiveRepository(connection, project)
        self.factory = self.repo.factory
        self._con = connection

    def _label(self, instance):
        for prop in ("schema:name", "dcterms:title", "shared:originalName"):
            labels = sorted(str(v) for v in values(instance, prop))
            if labels:
                return next((s[:-3] for s in labels if s.endswith("@de")), labels[0])
        return str(instance.iri)

    def _visible(self, iri, policy):
        try:
            readable_iri = _iri(iri)
        except OldapErrorValue:
            # A valid RDF identifier may be outside the API's absolute-IRI vocabulary.
            return None
        try:
            instance = self.factory.read(readable_iri)
            policy.require_data(instance, DP.DATA_VIEW)
            return instance
        except (OldapErrorNotFound, OldapErrorNoPermission):
            return None

    def _inspect(self, media_iri, policy):
        medium = self.factory.read(_iri(media_iri))
        policy.require_data(medium, DP.DATA_DELETE)
        if not policy.is_catalogued(medium):
            raise _conflict("STALE_REVIEW", "The medium is no longer catalogued.")
        review = _Review(medium)
        if transform_annotation_reason(medium, STAGED):
            review.blockers.append(
                {"reason": "ANNOTATED_MEDIUM", "label": self._label(medium)}
            )
        if (
            str(single(medium, "shared:mediaAccessMode") or "").strip().lower()
            == "external"
            or not str(single(medium, "shared:assetId") or "").strip()
            or not str(single(medium, "shared:path") or "").strip()
        ):
            review.blockers.append(
                {"reason": "EXTERNAL_ASSET", "label": self._label(medium)}
            )
        graph = f"{self.repo.project.projectShortName}:data"
        query = (
            policy.context.sparql_context
            + f"""SELECT DISTINCT ?source ?property ?local WHERE {{
            GRAPH ?graph {{ ?source ?property {medium.iri.toRdf} .
                FILTER NOT EXISTS {{ ?source a oldap:PropertyHistory }} }}
            BIND(?graph = {graph} AS ?local)
        }} ORDER BY ?source ?property"""
        )
        predicates = {
            canonical_iri(policy.context, key): key for key in (MEDIA, REFERENCE)
        }
        for row in resource_query(self._con, query)["results"]["bindings"]:
            subject = row["source"]
            # Foreign graphs, blank nodes and unreadable subjects block without disclosing identity.
            if subject["type"] != "uri" or row["local"]["value"] not in ("true", "1"):
                review.hidden = True
                continue
            iri, prop = subject["value"], row["property"]["value"]
            source = self._visible(iri, policy)
            if source is None:
                review.hidden = True
                continue
            relation = predicates.get(prop)
            reason = "RESOURCE_USE"
            try:
                if relation == REFERENCE and is_a(source, "shared:StagingFolder"):
                    reason = "FOLDER_PERMISSION"
                    policy.require_data(source, DP.DATA_UPDATE)
                    review.references[iri] = source
                    continue
                if relation == MEDIA and is_a(source, "shared:ArchiveUnit"):
                    reason = "PLACEMENT_PERMISSION"
                    policy.require_data(source, DP.DATA_UPDATE)
                    policy.require_structure()
                    review.placements[iri] = source
                    continue
            except OldapErrorNoPermission:
                pass
            review.blockers.append(
                {
                    "iri": iri,
                    "property": str(policy.context.iri2qname(prop) or prop),
                    "reason": reason,
                    "label": self._label(source),
                }
            )
        # The catalogue's semantic media-to-root edge is stored on the medium,
        # although users experience it as use by the archive object or event.
        if policy.publication:
            relation = str(
                policy.context.iri2qname(policy.publication["mediaToRootPropertyIri"])
            )
            for value in sorted(values(medium, relation), key=str):
                try:
                    iri = canonical_iri(policy.context, value)
                except (OldapErrorValue, KeyError):
                    review.hidden = True
                    continue
                root = self._visible(iri, policy)
                if root is None:
                    review.hidden = True
                else:
                    review.blockers.append(
                        {
                            "iri": iri,
                            "property": relation,
                            "reason": "RESOURCE_USE",
                            "label": self._label(root),
                        }
                    )
        self._targets(policy, review)
        return review

    def _targets(self, policy, review):
        """Prefer writable retained folders; otherwise find same-storage workspace folders."""
        path = str(single(review.medium, "shared:path") or "").strip("/")
        # The media server prefixes the organisation subpath with project and family.
        project = str(self.repo.project.projectShortName)
        parts = path.split("/", 2)
        storage = (
            parts[2]
            if len(parts) == 3
            and parts[0] == project
            and parts[1] in {"image", "video", "audio", "document", "model3d", "other"}
            else None
        )
        tree = StagingFolderTree(self._con, self.repo.project)

        areas = {}

        def eligible_area(iri):
            key = str(iri)
            if key not in areas:
                try:
                    area = self.factory.read(iri)
                    policy.require_data(area, DP.DATA_UPDATE)
                    areas[key] = (
                        (area, self._private_grants(area, policy))
                        if is_a(area, "shared:StagingArea")
                        else None
                    )
                except (OldapErrorNoPermission, OldapErrorNotFound, ArchiveConflict):
                    areas[key] = None
            return areas[key]

        def add(folder):
            try:
                policy.require_data(folder, DP.DATA_UPDATE)
                eligible = eligible_area(single(folder, AREA))
                if eligible is None:
                    return
                area, grants = eligible
                nodes = tree.path_to_root(folder.iri)
                if any(
                    tree._portable_name_key(tree._name(n)) in {"mobile", "trash"}
                    for n in nodes
                ):
                    return
                iri = canonical_iri(policy.context, folder.iri)
                label = " / ".join([self._label(area), *(tree._name(n) for n in nodes)])
                review.targets[iri] = _Target(folder, area, label, grants)
            except (OldapErrorNoPermission, OldapErrorNotFound):
                return

        for folder in review.references.values():
            add(folder)
        if review.targets or review.blockers or review.hidden or not storage:
            return
        # For non-retained media discover candidates only in an area owning this asset's storage.
        # Do not infer membership from a matching arbitrary prefix such as "BMG2".
        graph = f"{self.repo.project.projectShortName}:data"
        query = (
            policy.context.sparql_context
            + f"""SELECT DISTINCT ?folder ?path WHERE {{
            GRAPH {graph} {{ ?folder shared:inStagingArea ?area ; schema:name ?name .
                ?area shared:mediaPath ?path .
                FILTER(REPLACE(STR(?path), "^/+|/+$", "") = {json.dumps(storage)}) }} }} ORDER BY ?folder"""
        )
        reference_areas = {
            canonical_iri(policy.context, single(node, AREA))
            for node in review.references.values()
        }
        for row in resource_query(self._con, query)["results"]["bindings"]:
            if row["path"]["value"].strip("/") != storage:
                continue
            folder = self._visible(row["folder"]["value"], policy)
            if folder and is_a(folder, "shared:StagingFolder"):
                if (
                    not reference_areas
                    or canonical_iri(policy.context, single(folder, AREA))
                    in reference_areas
                ):
                    add(folder)

    def _describe(self, review, policy):
        def named(nodes):
            return [
                {"iri": iri, "label": self._label(node)}
                for iri, node in sorted(nodes.items())
            ]

        result = {
            "mediaIri": canonical_iri(policy.context, review.medium.iri),
            "references": named(review.references),
            "archivePlacements": named(review.placements),
            "targetFolders": [
                {
                    "iri": iri,
                    "label": entry.label,
                    "defaultRolePermission": next(
                        iter(entry.grants.values())
                    ).to_string(),
                }
                for iri, entry in sorted(review.targets.items())
            ],
            "blockers": review.blockers,
            "hasHiddenBlockers": review.hidden,
        }
        result["revision"] = _digest(
            [
                result,
                str(single(review.medium, "oldap:lastModificationDate")),
                [
                    (
                        iri,
                        str(single(entry.area, "shared:stagingDefaultRole")),
                        str(single(entry.area, "oldap:lastModificationDate")),
                    )
                    for iri, entry in sorted(review.targets.items())
                ],
            ]
        )
        return result

    def preview(self, body):
        """Return currently visible blockers, detachable memberships and valid destinations."""
        _fields(body, {"mediaIri"})
        policy = self.repo._policy()
        return self._describe(self._inspect(body["mediaIri"], policy), policy)

    def draft(self, body):
        """Return descriptive archive fields only to a current reader of the staged medium."""
        _fields(body, {"mediaIri"})
        policy = self.repo._policy()
        node = self.factory.read(_iri(body["mediaIri"]))
        policy.require_data(node, DP.DATA_VIEW)
        if not is_a(node, STAGED):
            raise OldapErrorValue("A return draft belongs to staged media.")
        return {"properties": read_return_draft(node, policy).get("properties", {})}

    def _private_grants(self, area, policy):
        role = single(area, "shared:stagingDefaultRole")
        if role is None:
            raise _conflict(
                "INVALID_HIERARCHY", "The destination lacks a private role."
            )
        iri = canonical_iri(policy.context, role)
        query = (
            policy.context.sparql_context
            + f"""ASK {{ GRAPH oldap:admin {{
            <{iri}> a oldap:Role ; oldap:definedByProject {policy.project.projectIri.toRdf} }} }}"""
        )
        public = policy.publication and policy.publication["publicRoleIri"]
        if (
            iri in {public, canonical_iri(policy.context, "oldap:Unknown")}
            or not resource_query(self._con, query)["boolean"]
        ):
            raise _conflict(
                "INVALID_HIERARCHY", "The destination lacks a private project role."
            )
        qname = policy.context.iri2qname(iri)
        if qname is None:
            raise _conflict(
                "INVALID_HIERARCHY", "The destination role has no project namespace."
            )
        permission = next(
            (
                p
                for other, p in area.attachedToRoleAnnotation.items()
                if canonical_iri(policy.context, other) == iri
            ),
            None,
        )
        if permission is None or permission < DP.DATA_UPDATE:
            raise _conflict(
                "INVALID_HIERARCHY", "The workspace has no editable default role grant."
            )
        return {str(qname): permission}

    def apply(self, body, *, operation_id):
        """Recheck the complete review under the writer gate and commit or replay an actor-scoped receipt."""
        _fields(body, {"mediaIri", "targetFolderIri", "revision"})
        operation_id = self.repo._operation_id(operation_id)
        medium, target = str(_iri(body["mediaIri"])), str(_iri(body["targetFolderIri"]))
        revision = body["revision"]
        if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{64}", revision):
            raise OldapErrorValue("A review revision is required.")
        fingerprint = _digest([medium, target, revision])
        with resource_transaction(self._con):
            policy = self.repo._policy()
            receipt = self.repo._receipt(
                policy, operation_id, command="return-to-staging"
            )
            if receipt:
                if receipt["requestDigest"] != fingerprint:
                    raise _conflict(
                        "IDEMPOTENCY_CONFLICT", "The operation ID was already used."
                    )
                return receipt["result"]
            review = self._inspect(medium, policy)
            if self._describe(review, policy)["revision"] != revision:
                raise _conflict(
                    "STALE_REVIEW", "The review changed; reload the current usages."
                )
            if review.hidden or review.blockers:
                raise _conflict(
                    "REFERENCE_IN_USE", "Other usages prevent returning this medium."
                )
            if target not in review.targets:
                raise OldapErrorNoPermission("The destination is unavailable.")
            destination = review.targets[target]
            snapshot = capture_return_draft(review.medium, policy)
            with reference_command(), audit_command(operation_id):
                for nodes, prop in (
                    (review.references, REFERENCE),
                    (review.placements, MEDIA),
                ):
                    for owner in nodes.values():
                        key = Xsd_QName(prop)
                        remaining = {
                            v
                            for v in values(owner, prop)
                            if canonical_iri(policy.context, v) != medium
                        }
                        if remaining:
                            owner[key] = remaining
                        else:
                            del owner[key]
                        owner.update()
            token = _reviewed_source.set(review.medium)
            try:
                review.medium.transform_class(
                    STAGED,
                    preserve_class=BASE,
                    expected_source_class=review.medium.name,
                    properties={
                        FOLDER_PARENT: [str(destination.folder.iri)],
                        AREA: [str(destination.area.iri)],
                        "shared:stagingStatus": ["shared:StagingStatusNew"],
                    },
                    attached_to_role=destination.grants,
                )
            finally:
                _reviewed_source.reset(token)
            result = {"mediaIri": medium, "targetFolderIri": target}
            record = {
                "requestDigest": fingerprint,
                "actor": canonical_iri(policy.context, self._con.userIri),
                "command": "return-to-staging",
                "time": datetime.now(timezone.utc).isoformat(),
                "result": result,
            }
            clear_return_draft(review.medium, policy)
            receipt_iri = self.repo._receipt_iri(
                policy, operation_id, command="return-to-staging"
            )
            self._con.transaction_update(
                f"""INSERT DATA {{ GRAPH <{RECEIPT_GRAPH}> {{
                <{receipt_iri}> <urn:oldap:archive:record> {json.dumps(json.dumps(record))} .
                {_draft_subject(review.medium, policy)} {DRAFT} {Literal(json.dumps(snapshot, ensure_ascii=False)).n3()} . }} }}"""
            )
            return result
