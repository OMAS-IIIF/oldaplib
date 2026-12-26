"""Offline range validation and SHACL datatype changes on real property models."""
from pathlib import Path
from unittest.mock import patch

import pytest
from rdflib import SH, XSD, Namespace

from oldaplib.src.dtypes.namespaceiri import NamespaceIRI
from oldaplib.src.enums.action import Action
from oldaplib.src.enums.propertyclassattr import PropClassAttr
from oldaplib.src.enums.xsd_datatypes import XsdDatatypes
from oldaplib.src.helpers.context import Context
from oldaplib.src.helpers.numeric import Numeric
from oldaplib.src.helpers.oldaperror import OldapErrorInconsistency
from oldaplib.src.helpers.property_validation import validate_value
from oldaplib.src.objectfactory import ResourceInstance
from oldaplib.src.project import Project
from oldaplib.src.propertyclass import PropertyClass
from oldaplib.src.resourceclass import ResourceClass
from oldaplib.src.xsd.xsd_decimal import Xsd_decimal
from oldaplib.src.xsd.xsd_double import Xsd_double
from oldaplib.src.xsd.xsd_float import Xsd_float
from oldaplib.src.xsd.xsd_int import Xsd_int
from oldaplib.src.xsd.xsd_integer import Xsd_integer
from oldaplib.src.xsd.xsd_qname import Xsd_QName
from oldaplib.test.test_reifier_shape import DatasetConnection


@pytest.fixture
def project():
    """Use a new in-memory dataset for each model."""
    return Project(con=DatasetConnection(), projectIri='https://example.org/project',
                   projectShortName='example', namespaceIri=NamespaceIRI('https://example.org/ns/'),
                   projectStart='2026-01-01')


@pytest.mark.parametrize('value, expected', [
    (0, Xsd_integer), ('100', Xsd_integer), (0.0, Xsd_float), ('12.5', Xsd_float),
    (Xsd_decimal('0'), Xsd_decimal), (Xsd_double(100.0), Xsd_double), (Xsd_int(0), Xsd_int),
])
def test_numeric_bound_types(value, expected):
    assert type(Numeric(value)) is expected


def test_bound_does_not_share_mutable_input():
    original = Xsd_int(5)
    bound = Numeric(original)
    original += 1
    assert bound == 5


def test_rectangle_with_integer_bounds(project):
    """Coerce and validate percentage coordinates during creation and assignment."""
    fields = {}
    for name in ('topX', 'topY', 'width', 'height'):
        iri = Xsd_QName(f'example:{name}')
        lower = {'minInclusive': 0} if name in ('topX', 'topY') else {'minExclusive': 0}
        fields[iri] = PropertyClass(con=project._con, project=project, property_class_iri=iri,
                                    datatype=XsdDatatypes.decimal, maxCount=1, maxInclusive=100, **lower)
    rectangle = type('Rectangle', (ResourceInstance,), {
        'project': project, 'name': 'Rectangle', 'superclass': {}, 'properties': fields,
        'user_default_roles': {},
    })
    obj = rectangle(**{'example:topX': 0.0, 'example:topY': 12.5,
                       'example:width': 100.0, 'example:height': 0.25})
    for iri in fields:
        assert isinstance(next(iter(obj.get(iri))), Xsd_decimal)
        obj[iri] = 12.5
        with pytest.raises(OldapErrorInconsistency, match='MAX_INCLUSIVE'):
            obj[iri] = 100.1
        position = iri.fragment in ('topX', 'topY')
        with pytest.raises(OldapErrorInconsistency, match='MIN_INCLUSIVE' if position else 'MIN_EXCLUSIVE'):
            obj[iri] = -0.1 if position else 0.0


def test_integer_values_with_decimal_bounds(project):
    prop = PropertyClass(con=project._con, project=project, property_class_iri='example:count',
                         datatype=XsdDatatypes.integer, minInclusive=Xsd_decimal('0.5'),
                         maxExclusive=Xsd_decimal('2.0'))
    validate_value(Xsd_integer(1), prop)
    with pytest.raises(OldapErrorInconsistency, match='MIN_INCLUSIVE'):
        validate_value(Xsd_integer(0), prop)
    with pytest.raises(OldapErrorInconsistency, match='MAX_EXCLUSIVE'):
        validate_value([Xsd_integer(1), Xsd_integer(2)], prop)


def test_type_only_bound_replacement(project):
    """Persist a datatype-only change and verify the RDF terms and fresh read."""
    con = project._con
    con.dataset.parse(Path(__file__).parents[1] / 'ontologies' / 'oldap.trig', format='trig')
    for prefix, namespace in Context(name=con.context_name).items():
        con.dataset.bind(str(prefix), str(namespace))
    system = Project(con=con, projectIri='http://oldap.org/base#SystemProject',
                     projectShortName='oldap', namespaceIri=NamespaceIRI('http://oldap.org/base#'),
                     projectStart='2026-01-01')
    iri = Xsd_QName('example:position')
    prop = PropertyClass(con=con, project=project, property_class_iri=iri,
                         datatype=XsdDatatypes.decimal, minInclusive=0, maxInclusive=100.0)
    with patch.object(ResourceClass, '_sysproject', system), patch.object(
            ResourceClass, '_sharedproject', project), patch(
            'oldaplib.src.resourceclass.CacheSingletonRedis') as cache, patch(
            'oldaplib.src.cachesingleton.CacheSingletonRedis'), patch(
            'oldaplib.src.resource_transaction.archive_coordination_enabled', return_value=False):
        cache.return_value.get.return_value = None
        resource = ResourceClass(con=con, project=project, owlclass_iri='example:Rectangle', properties=[prop])
        resource.create()
        field = resource[iri]
        field.minInclusive = 0
        field.maxInclusive = 100.0
        assert not field.changeset
        field.minInclusive = Xsd_decimal('0')
        field.oldapSetAttr('maxInclusive', Xsd_decimal('100'))
        for attr, previous in [(PropClassAttr.MIN_INCLUSIVE, Xsd_integer), (PropClassAttr.MAX_INCLUSIVE, Xsd_float)]:
            assert field.changeset[attr].action == Action.REPLACE
            assert type(field.changeset[attr].old_value) is previous
        resource.update()
        ns = Namespace('https://example.org/ns/')
        graph = con.dataset.graph(ns.shacl)
        node = graph.value(predicate=SH.path, object=ns.position)
        for predicate in (SH.minInclusive, SH.maxInclusive):
            assert graph.value(node, predicate, any=False).datatype == XSD.decimal
        loaded = ResourceClass.read(con, project, 'example:Rectangle', ignore_cache=True)[iri]
        assert isinstance(loaded.minInclusive, Xsd_decimal)
        assert isinstance(loaded.maxInclusive, Xsd_decimal)
        loaded.minInclusive = Xsd_decimal('0')
        assert not loaded.changeset
