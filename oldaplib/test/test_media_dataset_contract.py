"""Offline media property checks and an optional Fasnacht workspace contract."""

from pathlib import Path
import unittest

import yaml
from pyshacl import validate
from rdflib import Dataset, DCMITYPE, DCTERMS, Graph, Literal, Namespace, RDF, SH, URIRef

SHARED = Namespace("http://oldap.org/shared#")
EX = Namespace("https://example.test/media/")
FASNACHT = Path(__file__).resolve().parents[3] / "oldap-tools/fasnacht/fasnacht-onto.yaml"


class TestMediaDatasetContract(unittest.TestCase):
    """Exercise the bundled media constraints independently of any database."""

    @classmethod
    def setUpClass(cls) -> None:
        dataset = Dataset()
        dataset.parse(Path(__file__).parents[1] / "ontologies/shared.trig", format="trig")
        cls.shapes = dataset.graph(SHARED.shacl)

    def setUp(self) -> None:
        """Build a synthetic local asset before staging or archive placement."""
        self.data = Graph()
        self.data.add((EX.asset, DCTERMS.type, DCMITYPE.Dataset))
        self.data.add((EX.asset, SHARED.originalMimeType, Literal("model/gltf-binary")))
        self.data.add((EX.asset, SHARED.mediaAccessMode, Literal("local")))
        self.data.add((EX.asset, SHARED.protocol, Literal("http")))
        self.data.add((EX.asset, SHARED.derivativeName, Literal("web.glb")))

    def violations(self, *, staged: bool = False) -> set[URIRef]:
        """Validate OLDAP's combined property set and return failing paths.

        OLDAP inherits fields. Applying a closed parent separately via sh:node
        would incorrectly reject subclass fields. Focus only this synthetic node
        and omit unrelated Thing audit and authorization metadata.
        """
        graph = Graph()
        graph += self.shapes
        graph.add((EX.profile, RDF.type, SH.NodeShape))
        graph.add((EX.profile, SH.targetNode, EX.asset))
        graph.add((EX.profile, SH.closed, self.shapes.value(SHARED.MediaObjectShape, SH.closed)))
        sources = [SHARED.MediaObjectShape]
        if staged:
            sources.append(SHARED.StagingMediaObjectShape)
        for source in sources:
            for prop in self.shapes.objects(source, SH.property):
                graph.add((EX.profile, SH.property, prop))
        conforms, report, message = validate(self.data, shacl_graph=graph, focus_nodes=[EX.asset])
        paths = set(report.objects(None, SH.resultPath))
        self.assertEqual(conforms, not paths, message)
        return paths

    def test_dataset_discriminator(self) -> None:
        """Both media are valid datasets. Only the GLB has the model MIME type."""
        self.assertEqual(self.violations(), set())
        self.data.set((EX.asset, SHARED.originalMimeType, Literal("text/csv")))
        self.data.set((EX.asset, SHARED.derivativeName, Literal("table.csv")))
        self.assertEqual(self.violations(), set())
        self.data.set((EX.asset, DCTERMS.type, EX.Model3D))
        self.assertEqual(self.violations(), {DCTERMS.type})

    def test_mime_is_optional_but_singular(self) -> None:
        """The uploader must supply the discriminator even though OLDAP permits omission."""
        self.data.add((EX.asset, SHARED.originalMimeType, Literal("text/csv")))
        self.assertEqual(self.violations(), {SHARED.originalMimeType})
        self.data.remove((EX.asset, SHARED.originalMimeType, None))
        self.assertEqual(self.violations(), set())

    def test_staging_inherits_media_and_requires_placement(self) -> None:
        """A staged GLB needs the same folder, area and status as other assets."""
        self.assertIn((SHARED.StagingMediaObjectShape, SH.node, SHARED.MediaObjectShape), self.shapes)
        fields = {
            SHARED.inStagingArea: SHARED.StagingArea,
            SHARED.inStagingFolder: SHARED.StagingFolder,
            SHARED.stagingStatus: SHARED.StagingStatus,
        }
        self.assertEqual(self.violations(staged=True), set(fields))
        for index, (path, kind) in enumerate(fields.items()):
            target = EX[f"reference-{index}"]
            self.data.add((EX.asset, path, target))
            self.data.add((target, RDF.type, kind))
        self.assertEqual(self.violations(staged=True), set())

    def test_archive_unit_accepts_media(self) -> None:
        """Archive placement targets the common media class regardless of MIME."""
        links = [
            p for p in self.shapes.objects(SHARED.ArchiveUnitShape, SH.property)
            if self.shapes.value(p, SH.path) == SHARED.hasMediaObject
        ]
        self.assertEqual(len(links), 1)
        self.assertEqual(self.shapes.value(links[0], SH["class"]), SHARED.MediaObject)

    @unittest.skipUnless(FASNACHT.is_file(), "requires sibling oldap-tools checkout")
    def test_fasnacht_archive_contract(self) -> None:
        """Check project additions in the real YAML without importing a live model."""
        classes = yaml.safe_load(FASNACHT.read_text(encoding="utf-8"))["ontology"]["classes"]
        archive = classes["fasnacht:ArchiveMediaObject"]
        self.assertIn("shared:MediaObject", archive["superclass"])
        props = {p["iri"]: p for p in archive["properties"]}
        inherited = {
            "dcterms:type", "shared:originalMimeType", "shared:mediaAccessMode",
            "shared:protocol", "shared:derivativeName",
        }
        self.assertTrue(inherited.isdisjoint(props))
        required = {
            "dcterms:rights": "list:CreativeCommons",
            "fasnacht:contributingAgent": "fasnacht:Agent",
            "fasnacht:publicationStatus": "list:PublicationStatus",
        }
        mandatory = {key for key, p in props.items() if p.get("min_count", 0)}
        self.assertEqual(mandatory, set(required) | {"schema:name"})
        self.assertEqual(props["schema:name"]["datatype"], "rdf:langString")
        self.assertEqual(props["schema:name"]["min_count"], 1)
        for key, target in required.items():
            prop = props[key]
            self.assertEqual((prop["min_count"], prop["max_count"], prop["to_class"]), (1, 1, target))

        # A standalone record has no target. A linked record may depict either kind.
        link = props["fasnacht:archiveMediaObjectOf"]
        self.assertEqual(link.get("min_count", 0), 0)
        self.assertEqual(link["to_class"], "fasnacht:CarnivalThing")
        for kind in ("fasnacht:ArchiveObject", "fasnacht:CarnivalEvent"):
            self.assertIn(link["to_class"], classes[kind]["superclass"])
