"""Exercise usage discovery on an isolated RDF dataset and the coordinated return boundary."""

from contextlib import nullcontext
from dataclasses import replace
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from rdflib import Dataset, Literal, RDF, URIRef

from oldaplib.src.archive_domain import guard_resource_operation
from oldaplib.src.archive_policy import ArchiveConflict, ArchivePolicy
from oldaplib.src.archive_repository import ArchiveRepository
from oldaplib.src.archive_return import ArchiveReturn, is_reviewed_return
from oldaplib.src.enums.datapermissions import DataPermission as DP
from oldaplib.src.helpers.oldaperror import (
    OldapErrorNotFound,
    OldapErrorNoPermission,
    OldapErrorValue,
)
from oldaplib.src.xsd.dating import Dating
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_qname import Xsd_QName as Q
from oldaplib.test.test_archive_domain import (
    Area,
    BASE,
    EDITOR,
    Folder,
    Media,
    PROJECT,
    PolicyConnection,
    Resource,
    STRUCTURE,
    Unit,
)


class ArchiveReturnTest(unittest.TestCase):
    def setUp(self):
        # RDFLib lacks the backend RDF-star annotation dialect; its guard has a separate suite.
        self.annotations = self.enterContext(
            patch(
                "oldaplib.src.archive_return.transform_annotation_reason",
                return_value=None,
            )
        )
        self.con = PolicyConnection()
        self.ds = Dataset()
        self.data = self.ds.graph(URIRef(BASE + "data"))
        self.con.query = lambda q: json.loads(self.ds.query(q).serialize(format="json"))
        self.con.transaction_update = lambda q: self.ds.update(q)
        self.policy = ArchivePolicy(
            self.con,
            PROJECT,
            True,
            (STRUCTURE,),
            (EDITOR,),
            (BASE + "ArchiveMedia",),
            "https://schema.org/comment",
        )
        self.repo = object.__new__(ArchiveRepository)
        self.service = object.__new__(ArchiveReturn)
        self.repo.project = PROJECT
        self.repo._con = self.service._con = self.con
        self.repo._policy = lambda: self.policy
        self.service.repo = self.repo
        self.repo.factory = self.service.factory = Mock()
        self.resources = {}

        def read(iri):
            if str(iri) not in self.resources:
                raise OldapErrorNotFound("unavailable")
            return self.resources[str(iri)]

        self.service.factory.read.side_effect = read
        base = self.service.factory.createObjectInstance.return_value
        base.resolved_properties.return_value = {
            Q("shared:assetId"): None,
            Q("shared:path"): None,
            Q("dcterms:type"): None,
        }

        self.medium = self.node(
            Media,
            "medium",
            {
                "shared:assetId": ["asset"],
                "shared:path": ["test/image/org"],
                "schema:name": ["Titel@de"],
            },
            DP.DATA_DELETE,
        )
        self.medium.resolved_properties = lambda: self.medium.data
        self.medium.transform_class = Mock()
        self.area = self.node(
            Area,
            "area",
            {
                "schema:name": ["Arbeitsbereich"],
                "shared:stagingDefaultRole": [Iri("test:Editor")],
                "shared:mediaPath": ["org"],
            },
        )
        self.folder = self.node(
            Folder,
            "folder",
            {"schema:name": ["Stainlemer"], "shared:inStagingArea": [self.area.iri]},
        )
        self.tree = self.enterContext(
            patch("oldaplib.src.archive_return.StagingFolderTree")
        ).return_value
        self.tree.path_to_root.side_effect = lambda iri: [read(iri)]
        self.tree._name.side_effect = lambda n: next(iter(n.data[Q("schema:name")]))
        self.tree._portable_name_key.side_effect = str.casefold
        self.enterContext(patch.object(ArchivePolicy, "has_role", return_value=True))
        self.service.repo._receipt = Mock(return_value=None)
        self.enterContext(
            patch(
                "oldaplib.src.archive_return.resource_transaction",
                return_value=nullcontext(),
            )
        )
        self.grant_graph = self.ds.graph(self.term("oldap:admin"))
        self.grant_graph.add(
            (self.term("test:Editor"), RDF.type, self.term("oldap:Role"))
        )
        self.grant_graph.add(
            (
                self.term("test:Editor"),
                self.term("oldap:definedByProject"),
                URIRef(str(PROJECT.projectIri)),
            )
        )
        self.body = {"mediaIri": str(self.medium.iri)}

    def term(self, prop):
        return URIRef(str(self.policy.context.qname2iri(Q(prop))))

    def node(self, kind, name, props, permission=DP.DATA_UPDATE):
        # Mutations on the isolated RDF copy model the ResourceInstance.update boundary.
        class Mutable(kind):
            def __setitem__(owner, key, value):
                owner.data[key] = set(value)

            def __delitem__(owner, key):
                del owner.data[key]

        node = Mutable("urn:test:" + name, props, permission=permission)
        node.factory = self.service.factory
        node.update = Mock()
        self.resources[str(node.iri)] = node
        return node

    def use(self, node, prop):
        self.data.add(
            (URIRef(str(node.iri)), self.term(prop), URIRef(str(self.medium.iri)))
        )
        node.data[Q(prop)] = {self.medium.iri}

    def preview(self):
        return self.service.preview(self.body)

    def apply_body(self, preview):
        return {
            **self.body,
            "targetFolderIri": str(self.folder.iri),
            "revision": preview["revision"],
        }

    def test_revision_and_safe_detach_draft_acl(self):
        self.use(self.folder, "shared:referencedMediaObject")
        unit = self.node(Unit, "unit", {"schema:name": ["Archive@en"]})
        self.use(unit, "shared:hasMediaObject")
        self.medium.data[Q("test:dating")] = {Dating("1950")}
        preview = self.preview()
        self.assertEqual(
            preview["references"],
            [{"iri": str(self.folder.iri), "label": "Stainlemer"}],
        )
        self.assertEqual(len(preview["archivePlacements"]), 1)
        body = self.apply_body(preview)

        def transform(target, **kwargs):
            self.assertTrue(is_reviewed_return(self.medium, (target,), kwargs))
            self.assertEqual(
                kwargs["attached_to_role"], {"test:Editor": DP.DATA_UPDATE}
            )
            self.assertEqual(
                kwargs["properties"]["shared:inStagingArea"], [str(self.area.iri)]
            )

        self.medium.transform_class.side_effect = transform
        result = self.service.apply(body, operation_id=str(uuid4()))
        self.assertEqual(result["mediaIri"], str(self.medium.iri))
        self.assertFalse(
            is_reviewed_return(
                self.medium,
                ("shared:StagingMediaObject",),
                {"preserve_class": "shared:MediaObject"},
            )
        )
        self.folder.update.assert_called_once()
        unit.update.assert_called_once()
        self.assertNotIn(Q("shared:referencedMediaObject"), self.folder.data)
        with patch("oldaplib.src.archive_return.is_a", return_value=True):
            saved = self.service.draft(self.body)["properties"]
        self.assertEqual(saved["schema:name"], ["Titel@de"])
        self.assertEqual(saved["test:dating"][0]["dateStart"], [1950])
        self.assertNotIn("shared:assetId", saved)
        self.assertNotIn("oldap:lastModificationDate", saved)

    def test_uses_and_privacy(self):
        self.use(self.folder, "shared:referencedMediaObject")
        root = self.node(Resource, "root", {"schema:name": ["Anlass@de"]})
        self.medium.data[Q("test:linkedRoot")] = {root.iri}
        self.policy = replace(
            self.policy,
            publication={
                "mediaToRootPropertyIri": BASE + "linkedRoot",
                "statusPropertyIri": BASE + "status",
                "publicRoleIri": str(self.term("oldap:Unknown")),
            },
        )
        story = self.node(
            Resource, "story", {"schema:name": ["Öffentliche Geschichte@de"]}
        )
        self.use(story, "test:leadImage")
        hidden = self.node(
            Resource, "secret", {"schema:name": ["hidden"]}, DP.DATA_RESTRICTED
        )
        self.use(hidden, "test:leadImage")
        entry = URIRef("urn:test:historicEntry")
        history = self.ds.graph(URIRef(BASE + "history"))
        history.add((entry, RDF.type, self.term("oldap:PropertyHistory")))
        history.add(
            (entry, self.term("oldap:historyResource"), URIRef(str(self.medium.iri)))
        )
        preview = self.preview()
        self.assertTrue(preview["hasHiddenBlockers"])
        self.assertEqual(
            {u["iri"] for u in preview["blockers"]}, {str(root.iri), str(story.iri)}
        )
        self.assertNotIn("secret", json.dumps(preview))
        with self.assertRaises(ArchiveConflict):
            self.service.apply(self.apply_body(preview), operation_id=str(uuid4()))
        self.medium.transform_class.assert_not_called()
        self.data.remove((URIRef(str(hidden.iri)), None, None))
        self.assertFalse(self.preview()["hasHiddenBlockers"])

    def test_access_and_stale_review(self):
        self.use(self.folder, "shared:referencedMediaObject")
        before = self.preview()
        self.folder.permission = DP.DATA_VIEW
        now = self.preview()
        self.assertEqual(now["references"], [])
        self.assertEqual(now["blockers"][0]["reason"], "FOLDER_PERMISSION")
        with self.assertRaises(ArchiveConflict) as failure:
            self.service.apply(self.apply_body(before), operation_id=str(uuid4()))
        self.assertEqual(failure.exception.code, "STALE_REVIEW")
        self.medium.permission = DP.DATA_UPDATE
        with self.assertRaises(OldapErrorNoPermission):
            self.preview()

    def test_direct_upload_matches_complete_storage_path_and_excludes_external(self):
        for prop, value in [
            ("shared:inStagingArea", URIRef(str(self.area.iri))),
            ("schema:name", Literal("Stainlemer")),
        ]:
            self.data.add((URIRef(str(self.folder.iri)), self.term(prop), value))
        self.data.add(
            (URIRef(str(self.area.iri)), self.term("shared:mediaPath"), Literal("org"))
        )
        for family in ("image", "video", "audio", "document", "model3d", "other"):
            with self.subTest(family=family):
                self.medium.data[Q("shared:path")] = {f"test/{family}/org"}
                self.assertEqual(
                    self.preview()["targetFolders"][0]["iri"], str(self.folder.iri)
                )
                self.medium.data[Q("shared:path")] = {f"test/{family}/org-two"}
                self.assertEqual(self.preview()["targetFolders"], [])
        for suffix, mime in (("glb", "model/gltf-binary"), ("spz", "model/x.oldap.spz")):
            with self.subTest(format=suffix):
                self.medium.data[Q("shared:originalMimeType")] = {mime}
                self.medium.data[Q("shared:derivativeName")] = {f"web.{suffix}"}
                self.medium.data[Q("shared:path")] = {"test/model3d/org"}
                self.assertEqual(
                    [folder["iri"] for folder in self.preview()["targetFolders"]],
                    [str(self.folder.iri)],
                )
                for path in ("other/model3d/org", "test/model3d/org/sub", "test/model3d/org-two"):
                    self.medium.data[Q("shared:path")] = {path}
                    self.assertEqual(self.preview()["targetFolders"], [])
        self.medium.data[Q("shared:path")] = {"test/unknown/org"}
        self.assertEqual(self.preview()["targetFolders"], [])
        self.medium.data[Q("shared:mediaAccessMode")] = {"external"}
        self.assertEqual(self.preview()["blockers"][0]["reason"], "EXTERNAL_ASSET")

    def test_generic_delete_and_transform_stay_closed(self):
        for operation, kwargs in [
            ("delete", {}),
            ("transform_class", {"target_class": "shared:StagingMediaObject"}),
        ]:
            with self.subTest(operation):
                self.service.factory.createObjectInstance.return_value = Folder
                with self.assertRaises(ArchiveConflict):
                    guard_resource_operation(
                        self.medium, operation, (), kwargs, self.policy
                    )

    def test_closed_inputs(self):
        for method in [self.service.preview, self.service.draft]:
            for body in [
                {},
                {**self.body, "attachedToRole": {}},
                {"mediaIri": "test:medium"},
            ]:
                with (
                    self.subTest(method=method, body=body),
                    self.assertRaises(OldapErrorValue),
                ):
                    method(body)

    def test_replay_matches_actor_scoped_receipt_and_fails_for_changed_body(self):
        self.use(self.folder, "shared:referencedMediaObject")
        body = self.apply_body(self.preview())
        from oldaplib.src.archive_repository import _digest

        self.repo._receipt.return_value = {
            "requestDigest": _digest(
                [body["mediaIri"], body["targetFolderIri"], body["revision"]]
            ),
            "result": {
                "mediaIri": body["mediaIri"],
                "targetFolderIri": body["targetFolderIri"],
            },
        }
        self.assertEqual(
            self.service.apply(body, operation_id=str(uuid4())),
            self.repo._receipt.return_value["result"],
        )
        with self.assertRaises(ArchiveConflict) as ctx:
            self.service.apply(
                {**body, "revision": "0" * 64}, operation_id=str(uuid4())
            )
        self.assertEqual(ctx.exception.code, "IDEMPOTENCY_CONFLICT")
        self.medium.transform_class.assert_not_called()

    def test_hidden_outgoing_root_and_nonpublic_default_grant(self):
        self.policy = replace(
            self.policy,
            publication={
                "mediaToRootPropertyIri": BASE + "linkedRoot",
                "statusPropertyIri": BASE + "status",
                "publicRoleIri": str(self.term("oldap:Unknown")),
            },
        )
        self.medium.data[Q("test:linkedRoot")] = {Iri("urn:test:secretLink")}
        review = self.preview()
        self.assertTrue(review["hasHiddenBlockers"])
        self.assertNotIn("secretLink", json.dumps(review))
        self.area.data[Q("shared:stagingDefaultRole")] = {Iri("oldap:Unknown")}
        with self.assertRaises(ArchiveConflict):
            self.service._private_grants(self.area, self.policy)

    def test_abort_after_membership_edits_restores_owned_transaction(self):
        from oldaplib.src.resource_transaction import resource_transaction

        self.use(self.folder, "shared:referencedMediaObject")
        prop = self.term("shared:referencedMediaObject")
        triple = (URIRef(str(self.folder.iri)), prop, URIRef(str(self.medium.iri)))
        # Use the real library boundary; RDFLib models the backend's commit/abort.
        active = []
        self.con.in_transaction = lambda: bool(active)
        self.con.transaction_start = lambda: active.append(list(self.data))
        self.con.transaction_commit = lambda: active.pop()

        def abort():
            self.data.remove((None, None, None))
            for item in active.pop():
                self.data.add(item)

        self.con.transaction_abort = abort
        self.con.transaction_query = lambda q, **kwargs: self.con.query(q)
        self.folder.update.side_effect = lambda: self.data.remove(triple)
        self.medium.transform_class.side_effect = RuntimeError(
            "injected transform failure"
        )
        body = self.apply_body(self.preview())
        with (
            patch(
                "oldaplib.src.archive_return.resource_transaction", resource_transaction
            ),
            patch(
                "oldaplib.src.resource_transaction.archive_coordination_enabled",
                return_value=False,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                self.service.apply(body, operation_id=str(uuid4()))
        self.assertIn(triple, self.data)
        self.assertFalse(active)

    def test_unchanged_fields_restore_dating_graph_and_reject_changed_nodes(self):
        from oldaplib.src.archive_return_draft import restore_requested_fields
        from oldaplib.src.xsd.dating import OldapCalendar, DatePrecision
        from oldaplib.src.objectfactory import _dating_insert_triples_for_item

        self.use(self.folder, "shared:referencedMediaObject")
        child = Dating((1960,), iri=Iri("urn:test:childDate"))
        root = Dating(
            (1950,),
            (1959,),
            '«um 1950»\n""".',
            inCalendar=OldapCalendar.JULIAN,
            datePrecision=DatePrecision.DECADE,
            before={child},
            iri=Iri("urn:test:rootDate"),
        )
        self.medium.data[Q("test:dating")] = {root}
        # The date graph is actually stored, fingerprinted and read again.
        updates = _dating_insert_triples_for_item(root, set())
        self.ds.update(
            self.policy.context.sparql_context
            + "INSERT DATA { GRAPH test:data { "
            + "\n".join(updates)
            + " } }"
        )
        self.service.apply(self.apply_body(self.preview()), operation_id=str(uuid4()))
        markers = {
            key: {"useReturnedValue": True} for key in ("test:dating", "schema:name")
        }
        result = restore_requested_fields(
            self.medium, self.medium, markers, self.policy
        )
        self.assertEqual(result["schema:name"], ["Titel@de"])
        (restored,) = result["test:dating"]
        self.assertEqual(restored._normalizedStart, root._normalizedStart)
        self.assertEqual(restored._normalizedEnd, root._normalizedEnd)
        self.assertEqual(restored._datePrecision, DatePrecision.DECADE)
        self.assertEqual(restored._inCalendar, OldapCalendar.JULIAN)
        self.assertEqual(restored._verbatimDate, root._verbatimDate)
        self.assertEqual(
            str(next(iter(restored._beforeDating)).iri), "urn:test:childDate"
        )
        with self.assertRaises(OldapErrorValue):
            restore_requested_fields(
                self.medium,
                self.medium,
                {"oldap:attachedToRole": {"useReturnedValue": True}},
                self.policy,
            )
        self.data.add(
            (URIRef("urn:test:childDate"), self.term("schema:name"), Literal("changed"))
        )
        with self.assertRaises(ArchiveConflict):
            restore_requested_fields(self.medium, self.medium, markers, self.policy)

    def test_outside_api_iri_schemes_are_opaque_blockers(self):
        self.medium.data[Q("test:linkedRoot")] = {"tag:protected.example,2026:outgoing"}
        self.policy = replace(
            self.policy,
            publication={
                "mediaToRootPropertyIri": BASE + "linkedRoot",
                "statusPropertyIri": BASE + "status",
                "publicRoleIri": str(self.term("oldap:Unknown")),
            },
        )
        self.data.add(
            (
                URIRef("tag:protected.example,2026:incoming"),
                self.term("test:uses"),
                URIRef(str(self.medium.iri)),
            )
        )
        preview = self.preview()
        self.assertTrue(preview["hasHiddenBlockers"])
        self.assertNotIn("protected.example", json.dumps(preview))

    def test_annotation_reason_blocks_before_confirmation(self):
        self.annotations.return_value = "Model shape requires annotations."
        self.use(self.folder, "shared:referencedMediaObject")
        review = self.preview()
        self.assertEqual(review["blockers"][0]["reason"], "ANNOTATED_MEDIUM")
        with self.assertRaises(ArchiveConflict):
            self.service.apply(self.apply_body(review), operation_id=str(uuid4()))
        self.medium.transform_class.assert_not_called()

    def test_target_preview_uses_exact_private_role_permission(self):
        self.use(self.folder, "shared:referencedMediaObject")
        for permission in (DP.DATA_UPDATE, DP.DATA_DELETE, DP.DATA_PERMISSIONS):
            self.area.attachedToRoleAnnotation = {Q("test:Editor"): permission}
            self.assertEqual(
                self.preview()["targetFolders"][0]["defaultRolePermission"],
                permission.to_string(),
            )
        self.area.attachedToRoleAnnotation = {Q("test:Editor"): DP.DATA_VIEW}
        self.assertEqual(self.preview()["targetFolders"], [])
        self.area.data[Q("shared:stagingDefaultRole")] = {Iri("oldap:Unknown")}
        self.assertEqual(self.preview()["targetFolders"], [])
