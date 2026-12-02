"""Isolated checks for project-scoped class creation through DataModel.update()."""
import unittest
from pathlib import Path
from unittest.mock import patch

from rdflib import OWL, RDF, URIRef

from oldaplib.src.datamodel import DataModel
from oldaplib.src.enums.adminpermissions import AdminPermission
from oldaplib.src.helpers.oldaperror import OldapErrorNoPermission
from oldaplib.src.in_project import InProjectClass
from oldaplib.src.project import Project
from oldaplib.src.resourceclass import ResourceClass
from oldaplib.src.xsd.iri import Iri
from oldaplib.test.test_reifier_shape import DatasetConnection


class TestModelProjectPermissions(unittest.TestCase):
    """Exercise both library permission gates using the same IRI-keyed grants as a user."""

    def setUp(self):
        self.con = DatasetConnection()
        self.con.dataset.parse(Path(__file__).parents[1] / 'ontologies' / 'oldap.trig', format='trig')
        self.project = Project(con=self.con, projectIri='urn:uuid:20942be3-3555-4f37-a8ae-c06d19b4cb49',
                               projectShortName='postcards', namespaceIri='https://example.org/cards#')
        system = Project(con=self.con, projectIri='oldap:SystemProject', projectShortName='oldap',
                         namespaceIri='http://oldap.org/base#')
        self.enterContext(patch.object(ResourceClass, '_sysproject', system))
        self.enterContext(patch.object(ResourceClass, '_sharedproject', self.project))
        for module in ('datamodel', 'resourceclass', 'propertyclass', 'cachesingleton'):
            cache = self.enterContext(patch(f'oldaplib.src.{module}.CacheSingletonRedis'))
            cache.return_value.get.return_value = None

        self.model = DataModel(con=self.con, project=self.project)
        self.resource = ResourceClass(con=self.con, project=self.project, owlclass_iri='postcards:Actor')
        self.model[self.resource.owl_class_iri] = self.resource
        self.graph = self.con.dataset.graph(URIRef('https://example.org/cards#onto'))

    def test_model_admin_can_create_class_in_own_project(self):
        self.con.userdata.inProject = InProjectClass({self.project.projectIri: {AdminPermission.ADMIN_MODEL}})
        self.model.update()
        self.assertIn((URIRef('https://example.org/cards#Actor'), RDF.type, OWL.Class), self.graph)

    def test_other_project_model_permission_and_local_list_permission_cannot_write(self):
        self.con.userdata.inProject = InProjectClass({
            Iri('urn:uuid:46f762af-cfd8-4b61-898e-dfb783f9ebd2'): {AdminPermission.ADMIN_MODEL},
            self.project.projectIri: {AdminPermission.ADMIN_LISTS},
        })
        for write in (self.model.update, self.resource.create):
            with self.subTest(write=write.__qualname__):
                with self.assertRaisesRegex(OldapErrorNoPermission, 'ADMIN_MODEL permission for project "postcards"'):
                    write()
                self.assertEqual(len(self.graph), 0)
