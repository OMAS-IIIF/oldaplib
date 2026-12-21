"""Offline media property checks and an optional Fasnacht workspace contract."""

from pathlib import Path
import unittest

import yaml
from pyshacl import validate
from rdflib import BNode, Dataset, DCMITYPE, DCTERMS, Graph, Literal, Namespace, RDF, SH, URIRef

SHARED = Namespace("http://oldap.org/shared#")
EX = Namespace("https://example.test/media/")
FA = Namespace("http://fasnacht.digital/ns/")
SCHEMA = Namespace("https://schema.org/")
MODELS = {"glb": "model/gltf-binary", "spz": "model/x.oldap.spz"}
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

    def violations(
        self, *, node: URIRef = EX.asset, staged: bool = False, archive: bool = False
    ) -> set[URIRef]:
        """Validate OLDAP's combined property set and return failing paths.

        OLDAP inherits fields. Applying a closed parent separately via sh:node
        would incorrectly reject subclass fields. Focus only this synthetic node
        and omit unrelated Thing audit and authorization metadata.
        """
        graph = Graph()
        graph += self.shapes
        graph.add((EX.profile, RDF.type, SH.NodeShape))
        graph.add((EX.profile, SH.targetNode, node))
        graph.add((EX.profile, SH.closed, self.shapes.value(SHARED.MediaObjectShape, SH.closed)))
        sources = [SHARED.MediaObjectShape]
        if staged:
            sources.append(SHARED.StagingMediaObjectShape)
        for source in sources:
            for prop in self.shapes.objects(source, SH.property):
                graph.add((EX.profile, SH.property, prop))
        if archive:
            self.archive_properties(graph)
        # OLDAP treats the asserted resource class separately from media fields.
        asserted_type = BNode()
        graph.add((EX.profile, SH.property, asserted_type))
        graph.add((asserted_type, SH.path, RDF.type))
        conforms, report, message = validate(
            self.data, shacl_graph=graph, focus_nodes=[node], use_shapes=[EX.profile]
        )
        paths = set(report.objects(None, SH.resultPath))
        self.assertEqual(conforms, not paths, message)
        return paths

    def archive_properties(self, graph: Graph) -> None:
        """Project the YAML property constraints onto the inherited test shape."""
        model = yaml.safe_load(FASNACHT.read_text(encoding="utf-8"))["ontology"]
        graph.bind("fasnacht", model["project"]["namespace"])
        graph.bind("oldap", "http://oldap.org/base#")
        expand = graph.namespace_manager.expand_curie
        for field in model["classes"]["fasnacht:ArchiveMediaObject"]["properties"]:
            prop = BNode()
            graph.add((EX.profile, SH.property, prop))
            graph.add((prop, SH.path, expand(field["iri"])))
            for key, predicate in (("min_count", SH.minCount), ("max_count", SH.maxCount)):
                if key in field:
                    graph.add((prop, predicate, Literal(field[key])))
            if "datatype" in field:
                graph.add((prop, SH.datatype, expand(field["datatype"])))
            if "to_class" in field:
                target = field["to_class"]
                if target.startswith("list:"):
                    target = "fasnacht:" + target.removeprefix("list:") + "Node"
                graph.add((prop, SH["class"], expand(target)))

    @unittest.skipUnless(FASNACHT.is_file(), "requires sibling oldap-tools checkout")
    def test_model_round_trip(self) -> None:
        """Check identity and placement across serialized staging and archive graphs."""
        self.data = Graph()
        for position, (suffix, mime) in enumerate(MODELS.items(), 1):
            with self.subTest(format=suffix):
                medium = EX[suffix]
                identity = {
                    DCTERMS.type: DCMITYPE.Dataset,
                    SHARED.originalMimeType: Literal(mime),
                    SHARED.originalName: Literal(f"Piccolo.{suffix}"),
                    SHARED.derivativeName: Literal(f"web.{suffix}"),
                    SHARED.assetId: Literal(f"asset-{suffix}"),
                    SHARED.mediaAccessMode: Literal("local"),
                    SHARED.protocol: Literal("http"),
                    SHARED.path: Literal("fasnacht/model3d/org"),
                }
                for path, value in identity.items():
                    self.data.add((medium, path, value))
                self.assertEqual(self.violations(node=medium), set())
                placement = {
                    SHARED.inStagingArea: SHARED.StagingArea,
                    SHARED.inStagingFolder: SHARED.StagingFolder,
                    SHARED.stagingStatus: SHARED.StagingStatus,
                }
                for index, (path, kind) in enumerate(placement.items()):
                    target = EX[f"placement-{index}"]
                    self.data.add((medium, path, target))
                    self.data.add((target, RDF.type, kind))
                self.data.add((medium, RDF.type, SHARED.StagingMediaObject))
                staged = self.data.serialize(format="turtle")
                self.data = Graph().parse(data=staged, format="turtle")
                self.assertEqual(self.violations(node=medium, staged=True), set())
                for path in placement:
                    self.data.remove((medium, path, None))
                self.data.set((medium, RDF.type, FA.ArchiveMediaObject))
                self.data.add((medium, SCHEMA.name, Literal("Piccolo", lang="de")))
                self.data.add((medium, SCHEMA.position, Literal(position)))
                self.data.add((EX.unit, SHARED.hasMediaObject, medium))
                for path, kind in (
                    (FA.contributingAgent, FA.Agent),
                    (DCTERMS.creator, FA.Agent),
                    (FA.publicationStatus, FA.PublicationStatusNode),
                ):
                    target = EX[f"{suffix}-{path.split('/')[-1]}"]
                    self.data.add((medium, path, target))
                    self.data.add((target, RDF.type, kind))
                self.assertEqual(self.violations(node=medium, archive=True), {DCTERMS.rights})
                licence = EX[f"rights-{suffix}"]
                self.data.add((licence, RDF.type, FA.CreativeCommonsNode))
                self.data.add((medium, DCTERMS.rights, licence))
                # Standalone first, then explicitly link to the same depicted object.
                self.assertEqual(self.violations(node=medium, archive=True), set())
                self.data.add((medium, FA.archiveMediaObjectOf, EX.piccolo))
                self.data.add((EX.piccolo, RDF.type, FA.CarnivalThing))
                self.data = Graph().parse(data=self.data.serialize(format="turtle"), format="turtle")
                self.assertEqual(self.violations(node=medium, archive=True), set())
                for path, value in identity.items():
                    self.assertEqual(set(self.data.objects(medium, path)), {value})
                self.assertEqual(self.data.value(medium, FA.archiveMediaObjectOf), EX.piccolo)

        siblings = set(self.data.subjects(FA.archiveMediaObjectOf, EX.piccolo))
        self.assertEqual(siblings, {EX.glb, EX.spz})
        self.assertEqual(set(self.data.objects(EX.unit, SHARED.hasMediaObject)), siblings)
        for field in (SHARED.assetId, DCTERMS.rights, DCTERMS.creator, FA.contributingAgent,
                      FA.publicationStatus, SCHEMA.position):
            with self.subTest(field=field):
                values = {self.data.value(item, field, any=False) for item in siblings}
                self.assertNotIn(None, values)
                self.assertEqual(len(values), 2)
        # Removing the splat licence must leave the mesh valid.
        self.data.remove((EX.spz, DCTERMS.rights, None))
        self.assertEqual(self.violations(node=EX.glb, archive=True), set())
        self.assertEqual(self.violations(node=EX.spz, archive=True), {DCTERMS.rights})

    def test_dataset_search(self) -> None:
        """Filter projected type and MIME together, even with misleading file hints."""
        graph = Graph()
        fixtures = {
            **MODELS,
            "csv": "text/csv",
            "binary": "application/octet-stream",
            "absent": None,
            "image": MODELS["spz"],
        }
        for key, mime in fixtures.items():
            kind = DCMITYPE.StillImage if key == "image" else DCMITYPE.Dataset
            graph.add((EX[key], DCTERMS.type, kind))
            graph.add((EX[key], SHARED.derivativeName, Literal("web.glb" if key == "glb" else "web.spz")))
            if mime:
                graph.add((EX[key], SHARED.originalMimeType, Literal(mime)))
        for suffix, mime in MODELS.items():
            results = graph.query(
                "SELECT DISTINCT ?medium WHERE { ?medium dcterms:type dcmitype:Dataset ; "
                "shared:originalMimeType ?mime . }",
                initNs={"dcterms": DCTERMS, "dcmitype": DCMITYPE, "shared": SHARED},
                initBindings={"mime": Literal(mime)},
            )
            self.assertEqual(list(results), [(EX[suffix],)])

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
