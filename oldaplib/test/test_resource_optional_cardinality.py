"""Offline regressions using actual PropertyClass cardinality wrappers.

No repository is connected. Project identity is supplied in memory; every
property still runs the real model constructor, coercion and instance validators.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from oldaplib.src.dtypes.namespaceiri import NamespaceIRI
from oldaplib.src.helpers.oldaperror import OldapErrorValue
from oldaplib.src.iconnection import IConnection
from oldaplib.src.objectfactory import ResourceInstance
from oldaplib.src.propertyclass import PropertyClass
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_integer import Xsd_integer
from oldaplib.src.xsd.xsd_ncname import Xsd_NCName
from oldaplib.src.xsd.xsd_qname import Xsd_QName


TYPE = Xsd_QName('dcterms:type')
FIRST = 'urn:test:material-a'
SECOND = 'urn:test:material-b'


class TestResourceOptionalCardinality(unittest.TestCase):
    """A zero model minimum allows absence without weakening other constraints."""

    def setUp(self):
        network = patch('socket.socket', side_effect=AssertionError('Network forbidden'))
        network.start()
        self.addCleanup(network.stop)

    def model(self, minimum, *, inherited=False):
        """Create a real modeled property with its serialized integer cardinalities."""
        con = Mock(spec=IConnection, context_name='optional-cardinality-tests', userIri=Iri('urn:test:user'))
        identity = (Xsd_NCName('test'), Iri('urn:test:project'), NamespaceIRI('https://example.org/test/'))
        with patch('oldaplib.src.propertyclass.Project._read_identity', return_value=identity):
            prop = PropertyClass(con=con, project='test', property_class_iri=TYPE,
                                 toClass='test:ObjectTaxonomyNode', minCount=minimum, maxCount=1)
        self.assertIsInstance(prop.minCount, Xsd_integer)
        self.assertIsInstance(prop.maxCount, Xsd_integer)
        self.assertEqual(int(prop.minCount), minimum)
        properties = {TYPE: prop}
        superclass = {Xsd_QName('test:Base'): SimpleNamespace(properties=properties, superclass={}, owl_class_iri=Xsd_QName("test:Base"))} if inherited else {}
        return type('OfflineArchive', (ResourceInstance,), {
            'project': SimpleNamespace(projectShortName='test'), 'name': 'OfflineArchive',
            'superclass': superclass, 'properties': {} if inherited else properties,
            'user_default_roles': {},
        })

    def test_zero_minimum_allows_missing_direct_and_inherited_property(self):
        for inherited in (False, True):
            with self.subTest(inherited=inherited):
                obj = self.model(0, inherited=inherited)()
                self.assertIsNone(obj.get(TYPE))
                self.assertNotIn(TYPE, obj._values)

    def test_zero_minimum_allows_an_empty_constructor_collection(self):
        obj = self.model(0)(**{str(TYPE): []})
        self.assertFalse(obj.get(TYPE))

    def test_zero_minimum_allows_assignment_clearing_and_explicit_deletion(self):
        for empty in (None, []):
            with self.subTest(empty=empty):
                obj = self.model(0)(**{str(TYPE): FIRST})
                obj[TYPE] = empty
                self.assertNotIn(TYPE, obj._values)
        obj = self.model(0)(**{str(TYPE): FIRST})
        del obj[TYPE]
        self.assertNotIn(TYPE, obj._values)

    def test_positive_minimum_still_rejects_omission_and_empty_values(self):
        for inherited in (False, True):
            with self.subTest(inherited=inherited), self.assertRaises(OldapErrorValue):
                self.model(1, inherited=inherited)()
        with self.assertRaises(OldapErrorValue):
            self.model(1)(**{str(TYPE): []})
        for empty in (None, []):
            obj = self.model(1)(**{str(TYPE): FIRST})
            with self.subTest(empty=empty), self.assertRaises(OldapErrorValue):
                obj[TYPE] = empty
            self.assertEqual({str(value) for value in obj.get(TYPE)}, {FIRST})
        with self.assertRaises(OldapErrorValue):
            del obj[TYPE]

    def test_collection_mutation_respects_zero_and_positive_minimum(self):
        optional = self.model(0)(**{str(TYPE): FIRST})
        optional.get(TYPE).clear()
        self.assertFalse(optional.get(TYPE))
        required = self.model(1)(**{str(TYPE): FIRST})
        with self.assertRaises(OldapErrorValue):
            required.get(TYPE).clear()
        self.assertEqual({str(value) for value in required.get(TYPE)}, {FIRST})

    def test_maximum_still_applies_on_create_assign_and_collection_mutation(self):
        cls = self.model(0)
        with self.assertRaises(OldapErrorValue):
            cls(**{str(TYPE): [FIRST, SECOND]})
        obj = cls(**{str(TYPE): FIRST})
        with self.assertRaises(OldapErrorValue):
            obj[TYPE] = [FIRST, SECOND]
        with self.assertRaises(OldapErrorValue):
            obj.get(TYPE).add(Iri(SECOND))
        self.assertEqual({str(value) for value in obj.get(TYPE)}, {FIRST})

    def test_invalid_supplied_iri_still_rejected(self):
        with self.assertRaises(OldapErrorValue):
            self.model(0)(**{str(TYPE): 'not an iri'})
