import base64
import random
import string
import unittest
from types import SimpleNamespace
from pathlib import Path
from pprint import pprint
from time import sleep
from unittest.mock import Mock, patch

from rdflib import Graph

from oldaplib.src.cachesingleton import CacheSingletonRedis
from oldaplib.src.archive_tree import ArchiveTree
from oldaplib.src.datamodel import DataModel
from oldaplib.src.dtypes.namespaceiri import NamespaceIRI
from oldaplib.src.enums.adminpermissions import AdminPermission
from oldaplib.src.objectfactory import ResourceInstanceFactory, SortBy, ResourceInstance, SortDir, SortKind, SearchFilter, \
    LinkedResourceSearchFilter, CompOp, LogicOp, FTSearchFilter, HLSearchFilter, _lucene_query_fields, \
    _resource_from_construct, _read_resource_construct, _read_resource_summaries_construct, \
    ASSERTED_TYPE_PRED, READ_PERM_BINDING_PRED, READ_PERM_ROLE_PRED, READ_PERM_VALUE_PRED, \
    MAX_RESOURCE_SUMMARY_BATCH, MAX_RESOURCE_SUMMARY_PROPERTIES
from oldaplib.src.connection import Connection
from oldaplib.src.enums.action import Action
from oldaplib.src.enums.datapermissions import DataPermission
from oldaplib.src.enums.language import Language
from oldaplib.src.helpers.attributechange import AttributeChange
from oldaplib.src.helpers.context import Context
from oldaplib.src.helpers.langstring import LangString
from oldaplib.src.helpers.oldaperror import OldapErrorNotFound, OldapErrorValue, OldapErrorNoPermission, \
    OldapErrorInUse, OldapErrorKey, OldapErrorInconsistency
from oldaplib.src.role import Role
from oldaplib.src.project import Project
from oldaplib.src.user import User
from oldaplib.src.xsd.geo_wktLiteral import Geo_wktLiteral
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_anyuri import Xsd_anyURI
from oldaplib.src.xsd.xsd_base64binary import Xsd_base64Binary
from oldaplib.src.xsd.xsd_boolean import Xsd_boolean
from oldaplib.src.xsd.xsd_byte import Xsd_byte
from oldaplib.src.xsd.xsd_date import Xsd_date
from oldaplib.src.xsd.xsd_datetime import Xsd_dateTime
from oldaplib.src.xsd.xsd_datetimestamp import Xsd_dateTimeStamp
from oldaplib.src.xsd.xsd_decimal import Xsd_decimal
from oldaplib.src.xsd.xsd_double import Xsd_double
from oldaplib.src.xsd.xsd_duration import Xsd_duration
from oldaplib.src.xsd.xsd_float import Xsd_float
from oldaplib.src.xsd.xsd_gday import Xsd_gDay
from oldaplib.src.xsd.xsd_gmonth import Xsd_gMonth
from oldaplib.src.xsd.xsd_gmonthday import Xsd_gMonthDay
from oldaplib.src.xsd.xsd_gyear import Xsd_gYear
from oldaplib.src.xsd.xsd_gyearmonth import Xsd_gYearMonth
from oldaplib.src.xsd.xsd_hexbinary import Xsd_hexBinary
from oldaplib.src.xsd.xsd_id import Xsd_ID
from oldaplib.src.xsd.xsd_idref import Xsd_IDREF
from oldaplib.src.xsd.xsd_int import Xsd_int
from oldaplib.src.xsd.xsd_integer import Xsd_integer
from oldaplib.src.xsd.xsd_language import Xsd_language
from oldaplib.src.xsd.xsd_long import Xsd_long
from oldaplib.src.xsd.xsd_ncname import Xsd_NCName
from oldaplib.src.xsd.xsd_negativeinteger import Xsd_negativeInteger
from oldaplib.src.xsd.xsd_nmtoken import Xsd_NMTOKEN
from oldaplib.src.xsd.xsd_nonnegativeinteger import Xsd_nonNegativeInteger
from oldaplib.src.xsd.xsd_nonpositiveinteger import Xsd_nonPositiveInteger
from oldaplib.src.xsd.xsd_normalizedstring import Xsd_normalizedString
from oldaplib.src.xsd.xsd_positiveinteger import Xsd_positiveInteger
from oldaplib.src.xsd.xsd_qname import Xsd_QName
from oldaplib.src.xsd.xsd_short import Xsd_short
from oldaplib.src.xsd.xsd_string import Xsd_string
from oldaplib.src.xsd.xsd_time import Xsd_time
from oldaplib.src.xsd.xsd_token import Xsd_token
from oldaplib.src.xsd.xsd_unsignedbyte import Xsd_unsignedByte
from oldaplib.src.xsd.xsd_unsignedint import Xsd_unsignedInt
from oldaplib.src.xsd.xsd_unsignedlong import Xsd_unsignedLong
from oldaplib.src.xsd.xsd_unsignedshort import Xsd_unsignedShort
from oldaplib.src.xsd.dating import Dating, DatePrecision
from oldaplib.src.xsd.listnode import HListNode, HListNodeRef
from redis.commands.search.aggregation import SortDirection

from oldaplib.src.helpers.query_processor import QueryProcessor


def find_project_root(current_path):
    # Climb up the directory hierarchy and check for a marker file
    path = Path(current_path).absolute()
    while not (path / 'pyproject.toml').exists():
        if path.parent == path:
            # Root of the filesystem, file not found
            raise RuntimeError('Project root not found')
        path = path.parent
    return path


class TestLuceneFulltextFilter(unittest.TestCase):

    def test_ftfilter_uses_ncname_field_name(self):
        ftfilter = FTSearchFilter('storyContent', 'geschichte')

        self.assertEqual(str(ftfilter.field_name), 'storyContent')
        self.assertEqual(_lucene_query_fields([ftfilter]), 'storyContent:geschichte')
        self.assertNotIn('fasnacht:storyContent', _lucene_query_fields([ftfilter]))

    def test_ftfilter_rejects_qname_field_name(self):
        with self.assertRaises(OldapErrorValue):
            FTSearchFilter('fasnacht:storyContent', 'geschichte')

    def test_ftfilter_keeps_lucene_logic_and_escapes_sparql_string_literal(self):
        fields = _lucene_query_fields([
            FTSearchFilter('storyContent', 'Basel "Morgestraich"'),
            'AND',
            FTSearchFilter('abstract', 'Larve'),
        ])

        self.assertEqual(fields, 'storyContent:Basel \\"Morgestraich\\" AND abstract:Larve')


class TestResourceConstructModelFiltering(unittest.TestCase):

    @staticmethod
    def construct_with_inferred_descriptions():
        resource_iri = Iri('urn:uuid:86fe799c-c562-4c76-a744-5112ab94e12e', validate=False)
        description = Xsd_string('Beschriebener Entwurf')
        model_predicate = Xsd_QName('schema:description', validate=False)
        return resource_iri, description, model_predicate, {
            resource_iri: {
                Xsd_QName('rdf:type', validate=False): Xsd_QName('fasnacht:ArchiveMediaObject', validate=False),
                model_predicate: description,
                Iri('http://ogp.me/ns#description', validate=False): description,
                Xsd_QName('dcterms:description', validate=False): description,
            },
        }

    def test_ignores_inferred_predicate_outside_resource_model(self):
        resource_iri, description, model_predicate, construct_data = self.construct_with_inferred_descriptions()

        _, kwargs = _resource_from_construct(
            resource_iri,
            construct_data,
            {model_predicate: None},
        )

        self.assertEqual(kwargs['description'], description)
        self.assertEqual(kwargs['attachedToRole'], {})
        self.assertEqual(set(kwargs), {'description', 'attachedToRole'})

    def test_read_data_ignores_inferred_predicates_outside_resource_model(self):
        resource_iri, description, model_predicate, construct_data = self.construct_with_inferred_descriptions()
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://example.org/users/editor', validate=False),
        )

        with patch('oldaplib.src.objectfactory.OldapList.ensure_list_node_context'), \
                patch('oldaplib.src.objectfactory._read_resource_construct', return_value=construct_data):
            data = ResourceInstance.read_data(
                con=con,
                projectShortName='fasnacht',
                iri=resource_iri,
                allowed_properties={model_predicate: None},
            )

        self.assertEqual(data['schema:description'], [description])
        self.assertEqual(data['rdf:type'], [Xsd_QName('fasnacht:ArchiveMediaObject', validate=False)])
        self.assertNotIn('dcterms:description', data)

    def test_factory_read_data_returns_asserted_types_from_same_construct(self):
        """Factory reads must not require a preliminary type query."""
        resource_iri, description, model_predicate, construct_data = self.construct_with_inferred_descriptions()
        concrete_type = Xsd_QName('fasnacht:ArchiveMediaObject', validate=False)
        inferred_type = Xsd_QName('oldap:Thing', validate=False)
        construct_data[resource_iri][Xsd_QName('rdf:type', validate=False)] = [
            concrete_type,
            inferred_type,
        ]
        construct_data[resource_iri][ASSERTED_TYPE_PRED] = concrete_type
        construct_data[resource_iri][READ_PERM_BINDING_PRED] = [
            {
                READ_PERM_ROLE_PRED: Xsd_QName('oldap:Unknown', validate=False),
                READ_PERM_VALUE_PRED: Xsd_QName('oldap:DATA_VIEW', validate=False),
            },
            {
                READ_PERM_ROLE_PRED: Xsd_QName('chama:Editors', validate=False),
                READ_PERM_VALUE_PRED: Xsd_QName('oldap:DATA_UPDATE', validate=False),
            },
        ]

        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://example.org/users/editor', validate=False),
        )
        factory = object.__new__(ResourceInstanceFactory)
        factory._con = con
        factory._project = SimpleNamespace(projectShortName=Xsd_NCName('fasnacht'))
        instance_class = Mock()
        instance_class.resolved_properties.return_value = {model_predicate: None}

        with patch('oldaplib.src.objectfactory.OldapList.ensure_list_node_context'), \
                patch('oldaplib.src.objectfactory._read_resource_construct', return_value=construct_data) as read, \
                patch.object(
                    ResourceInstanceFactory,
                    '_ResourceInstanceFactory__select_resource_type',
                    return_value=concrete_type,
                ), \
                patch.object(factory, 'createObjectInstance', return_value=instance_class):
            result = factory.read_data(resource_iri)

        read.assert_called_once()
        self.assertEqual(result.resource_class, concrete_type)
        self.assertEqual(result.asserted_types, (concrete_type,))
        self.assertEqual(result.data['rdf:type'], [concrete_type, inferred_type])
        self.assertEqual(result.data['schema:description'], [description])
        self.assertEqual(result.data[Xsd_QName('oldap:attachedToRole')], {
            Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW,
            Xsd_QName('chama:Editors'): DataPermission.DATA_UPDATE,
        })
        self.assertNotIn(str(ASSERTED_TYPE_PRED), result.data)

    def test_resource_construct_marks_explicit_project_graph_types(self):
        """The main CONSTRUCT must carry asserted types without another query."""
        context_name = f'ASSERTED_TYPES_{self.id()}'
        context = Context(name=context_name)
        context['fasnacht'] = NamespaceIRI('http://example.org/fasnacht#')
        con = Mock()
        con.context_name = context_name
        con.query.return_value = Graph()

        # Exercise the real default query boundary on this lightweight connection.
        from oldaplib.src.iconnection import IConnection
        con._resource_read_query.side_effect = lambda *args, **kwargs: IConnection._resource_read_query(con, *args, **kwargs)

        _read_resource_construct(
            con=con,
            graph=Xsd_NCName('fasnacht'),
            iri=Iri('fasnacht:Photo', validate=False),
            user_iri=Iri('oldap:User', validate=False),
            include_creator=True,
        )

        con.query.assert_called_once()
        query = con.query.call_args.args[0]
        self.assertIn('oldap:_assertedType ?assertedType', query)
        self.assertIn('GRAPH fasnacht:data', query)
        self.assertIn('fasnacht:Photo a ?assertedType', query)
        self.assertIn('oldap:_readRole ?attachedRole', query)
        self.assertIn('oldap:_readDataPermission ?attachedDataperm', query)

    def test_summary_construct_batches_resources_and_requested_properties(self):
        """Summary query generation must use one bounded VALUES request."""
        context_name = f'RESOURCE_SUMMARIES_{self.id()}'
        context = Context(name=context_name)
        context['chama'] = NamespaceIRI('http://chama.salsah.org/ns/')
        con = Mock()
        con.context_name = context_name
        con.userIri = Iri('oldap:User', validate=False)
        con.query.return_value = Graph()

        from oldaplib.src.iconnection import IConnection
        con._resource_summaries_query.side_effect = lambda *args, **kwargs: IConnection._resource_summaries_query(con, *args, **kwargs)

        _read_resource_summaries_construct(
            con=con,
            graph=Xsd_NCName('chama'),
            iris=[Iri('chama:One', validate=False), Iri('chama:Two', validate=False)],
            include_properties={Xsd_QName('schema:name')},
        )

        con.query.assert_called_once()
        query = con.query.call_args.args[0]
        self.assertIn('VALUES ?resource { chama:One chama:Two }', query)
        self.assertIn('VALUES ?predicate { rdf:type schema:name }', query)
        self.assertIn('?resource oldap:createdBy oldap:User', query)
        self.assertIn('?resource oldap:attachedToRole ?accessRole', query)

    def test_factory_summary_batch_is_ordered_and_omits_unreadable_resources(self):
        """One factory call must return only readable summaries in input order."""
        first = Iri('chama:First', validate=False)
        hidden = Iri('chama:Hidden', validate=False)
        second = Iri('chama:Second', validate=False)
        concrete_type = Xsd_QName('chama:Photograph', validate=False)
        name_property = Xsd_QName('schema:name', validate=False)
        construct_data = {
            first: {
                Xsd_QName('rdf:type', validate=False): concrete_type,
                ASSERTED_TYPE_PRED: concrete_type,
                name_property: Xsd_string('First'),
            },
            second: {
                Xsd_QName('rdf:type', validate=False): concrete_type,
                ASSERTED_TYPE_PRED: concrete_type,
                name_property: Xsd_string('Second'),
            },
        }
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('oldap:User', validate=False),
        )
        factory = object.__new__(ResourceInstanceFactory)
        factory._con = con
        factory._project = SimpleNamespace(projectShortName=Xsd_NCName('chama'))
        instance_class = Mock()
        instance_class.resolved_properties.return_value = {name_property: None}

        with patch('oldaplib.src.objectfactory.OldapList.ensure_list_node_context'), \
                patch(
                    'oldaplib.src.objectfactory._read_resource_summaries_construct',
                    return_value=construct_data,
                ) as read, \
                patch.object(
                    ResourceInstanceFactory,
                    '_ResourceInstanceFactory__select_resource_type',
                    return_value=concrete_type,
                ), \
                patch.object(factory, 'createObjectInstance', return_value=instance_class):
            result = factory.read_summaries(
                [first, hidden, second, first],
                include_properties=[name_property],
            )

        read.assert_called_once()
        self.assertEqual(list(result), [first, second])
        self.assertEqual(result[first].data['schema:name'], [Xsd_string('First')])
        self.assertEqual(result[second].data['schema:name'], [Xsd_string('Second')])

    def test_factory_summary_batch_rejects_more_than_bound(self):
        """The library boundary must cap resource batches independent of HTTP."""
        factory = object.__new__(ResourceInstanceFactory)
        with self.assertRaisesRegex(OldapErrorValue, str(MAX_RESOURCE_SUMMARY_BATCH)):
            factory.read_summaries(
                [f'urn:uuid:00000000-0000-4000-8000-{index:012d}' for index in range(101)]
            )

        with self.assertRaisesRegex(OldapErrorValue, str(MAX_RESOURCE_SUMMARY_PROPERTIES)):
            factory.read_summaries(
                ['urn:uuid:00000000-0000-4000-8000-000000000001'],
                include_properties=[f'test:property{index}' for index in range(33)],
            )


class TestSearchQueryGeneration(unittest.TestCase):

    def test_optional_comparisons_require_values_per_boolean_branch(self):
        """Missing properties must not match equality or disable another OR branch."""
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(context_name='DEFAULT',
                              userIri=Iri('urn:test:reader'), query=query)
        project = SimpleNamespace(projectShortName=Xsd_NCName('test'))
        parent = SearchFilter(Xsd_QName('shared:parentArchiveUnit'), CompOp.EQ,
                              Iri('urn:test:parent'))
        title = SearchFilter(Xsd_QName('dcterms:title'), CompOp.EQ, Xsd_string('Match'))
        absent = SearchFilter(Xsd_QName('shared:parentArchiveUnit'), CompOp.NOT_EXISTS,
                              Xsd_QName('shared:parentArchiveUnit'))
        for count_only in (False, True):
            with self.subTest(count_only=count_only):
                query.return_value = {
                    'head': {'vars': ['numResult']},
                    'results': {'bindings': [{'numResult': {'type': 'literal', 'value': '0',
                        'datatype': 'http://www.w3.org/2001/XMLSchema#integer'}}]},
                } if count_only else {'head': {'vars': ['res']}, 'results': {'bindings': []}}
                with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
                    ResourceInstance.search(con=con, project='test', resClass='shared:ArchiveUnit',
                                            filter=[parent, LogicOp.OR, title], countOnly=count_only)
                sparql = query.call_args[0][0]
                self.assertIn('OPTIONAL { ?res shared:parentArchiveUnit ?parentArchiveUnit . }', sparql)
                self.assertIn('FILTER((BOUND(?parentArchiveUnit) && (?parentArchiveUnit = <urn:test:parent>))'
                              ' || (BOUND(?title) && (?title = """Match"""^^xsd:string)))', sparql)
        query.return_value = {'head': {'vars': ['res']}, 'results': {'bindings': []}}
        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            ResourceInstance.search(con=con, project='test', resClass='shared:ArchiveUnit',
                                    filter=[absent])
        sparql = query.call_args[0][0]
        self.assertIn('FILTER(NOT EXISTS { ?res shared:parentArchiveUnit ?parentArchiveUnit . })', sparql)
        self.assertNotIn('BOUND(?parentArchiveUnit)', sparql)


    def test_search_archive_media_object_paging_query_uses_resource_subquery(self):
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass', 'assetId']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('fasnacht'))

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            ResourceInstance.search(
                con=con,
                project='fasnacht',
                resClass='fasnacht:ArchiveMediaObject',
                sortBy=[SortBy('shared:assetId', SortDir.asc)],
                limit=32,
                offset=0,
            )

        sparql = query.call_args[0][0]
        self.assertIn('SELECT DISTINCT ?res ?resclass ?assetId', sparql)
        self.assertRegex(sparql, r'\{\s*SELECT \?res \(MIN\(\?sort_0_raw\) AS \?sort_0_key\)')
        self.assertIn('(COUNT(?sort_0_raw) = 0 AS ?sort_0_unbound)', sparql)
        self.assertIn('OPTIONAL { ?res shared:assetId ?sort_0_raw . }', sparql)
        self.assertIn('GROUP BY ?res', sparql)
        self.assertIn('ORDER BY ASC(?sort_0_unbound) ASC(?sort_0_key) ASC(STR(?res))', sparql)
        self.assertIn('LIMIT 32 OFFSET 0', sparql)
        self.assertEqual(sparql.count('LIMIT 32 OFFSET 0'), 1)
        self.assertIn('OPTIONAL { ?res shared:assetId ?assetId }', sparql)

    def test_search_outer_property_rows_deduplicate_to_resource_page(self):
        bindings = [
            {
                'res': {'type': 'uri', 'value': f'urn:uuid:archive-media-object-{index:02d}'},
                'resclass': {'type': 'uri', 'value': 'http://fasnacht.digital/ns/ArchiveMediaObject'},
                'assetId': {'type': 'literal', 'value': f'asset-{index:02d}'},
                'archiveMediaObjectOf': {'type': 'uri', 'value': f'urn:uuid:archive-object-{index:02d}'},
            }
            for index in range(32)
        ]
        bindings.insert(1, {
            'res': {'type': 'uri', 'value': 'urn:uuid:archive-media-object-00'},
            'resclass': {'type': 'uri', 'value': 'http://fasnacht.digital/ns/ArchiveMediaObject'},
            'assetId': {'type': 'literal', 'value': 'asset-00'},
            'archiveMediaObjectOf': {'type': 'uri', 'value': 'urn:uuid:archive-object-extra'},
        })
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass', 'assetId', 'archiveMediaObjectOf']},
            'results': {'bindings': bindings},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('fasnacht'),
                                  namespaceIri=NamespaceIRI('http://fasnacht.digital/ns/'))

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            result = ResourceInstance.search(
                con=con,
                project='fasnacht',
                resClass='fasnacht:ArchiveMediaObject',
                includeProperties={Xsd_QName('shared:assetId'), Xsd_QName('fasnacht:archiveMediaObjectOf')},
                sortBy=[SortBy('shared:assetId', SortDir.asc)],
                limit=32,
                offset=0,
            )

        self.assertEqual(len(result), 32)
        self.assertEqual(len(result[0]['fasnacht:archiveMediaObjectOf']), 2)

    def test_search_paging_should_use_resource_level_subquery_before_property_projection(self):
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass', 'assetId']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('fasnacht'))

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            ResourceInstance.search(
                con=con,
                project='fasnacht',
                resClass='fasnacht:ArchiveMediaObject',
                includeProperties={Xsd_QName('shared:assetId'), Xsd_QName('schema:name')},
                sortBy=[SortBy('shared:assetId', SortDir.asc)],
                limit=32,
                offset=32,
            )

        sparql = query.call_args[0][0]
        self.assertRegex(sparql, r'\{\s*SELECT \?res \(MIN\(\?sort_0_raw\) AS \?sort_0_key\)')
        self.assertRegex(
            sparql,
            r'ORDER BY ASC\(\?sort_0_unbound\) ASC\(\?sort_0_key\) ASC\(STR\(\?res\)\)\s+LIMIT 32 OFFSET 32\s*\}',
        )
        self.assertLess(sparql.index('LIMIT 32 OFFSET 32'),
                        sparql.index('OPTIONAL { ?res schema:name ?name }'))

    def test_search_without_sort_still_pages_distinct_resources_before_projection(self):
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass', 'archiveMediaObjectOf']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('fasnacht'))

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            ResourceInstance.search(
                con=con,
                project='fasnacht',
                resClass='fasnacht:ArchiveMediaObject',
                includeProperties={Xsd_QName('fasnacht:archiveMediaObjectOf')},
                limit=32,
                offset=64,
            )

        sparql = query.call_args[0][0]
        self.assertRegex(sparql, r'\{\s*SELECT DISTINCT \?res\s+WHERE')
        self.assertLess(sparql.index('LIMIT 32 OFFSET 64'),
                        sparql.index('OPTIONAL { ?res fasnacht:archiveMediaObjectOf ?archiveMediaObjectOf }'))

    def test_linked_resource_filter_searches_one_hop_property(self):
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass', 'pageDesignation']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('test'))

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            ResourceInstance.search(
                con=con,
                project='test',
                resClass='test:Page',
                includeProperties={Xsd_QName('test:pageDesignation')},
                filter=[
                    LinkedResourceSearchFilter(
                        linkProp='test:pageInBook',
                        linkedClass='test:Book',
                        prop='test:title',
                        op=CompOp.CONTAINS,
                        value=Xsd_string('Spez'),
                    )
                ],
                limit=10,
                offset=0,
            )

        sparql = query.call_args[0][0]
        self.assertIn('?res test:pageInBook ?linked_0 .', sparql)
        self.assertIn('?linked_0 rdf:type test:Book .', sparql)
        self.assertIn('?linked_0 test:title ?linked_0_title .', sparql)
        self.assertIn('CONTAINS(LCASE(STR(?linked_0_title)), LCASE(STR("Spez")))', sparql)
        self.assertIn('(BOUND(?linked_0_title) && (CONTAINS(', sparql)
        self.assertLess(sparql.index('?res test:pageInBook ?linked_0 .'),
                        sparql.index('LIMIT 10 OFFSET 0'))
        self.assertLess(sparql.index('LIMIT 10 OFFSET 0'),
                        sparql.index('OPTIONAL { ?res test:pageDesignation ?pageDesignation }'))

    def test_linked_resource_filter_can_require_linked_permissions(self):
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('test'))

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project):
            ResourceInstance.search(
                con=con,
                project='test',
                resClass='test:Page',
                filter=[
                    LinkedResourceSearchFilter(
                        linkProp='test:pageInBook',
                        linkedClass='test:Book',
                        prop='test:title',
                        op=CompOp.CONTAINS,
                        value=Xsd_string('Spez'),
                        checkLinkedPermissions=True,
                    )
                ],
            )

        sparql = query.call_args[0][0]
        self.assertIn('?linked_0 oldap:attachedToRole ?linked_0_role .', sparql)
        self.assertIn('<< ?linked_0 oldap:attachedToRole ?linked_0_role >> oldap:hasDataPermission ?linked_0_DataPermission .', sparql)
        self.assertIn('FILTER(?linked_0_permval >= "2"^^xsd:integer)', sparql)

    def test_hlfilter_matches_resources_in_selected_subtree(self):
        query = Mock(return_value={
            'head': {'vars': ['res', 'resclass']},
            'results': {'bindings': []},
        })
        con = SimpleNamespace(
            context_name='DEFAULT',
            userIri=Iri('https://orcid.org/0000-0003-1681-4036', validate=False),
            query=query,
        )
        project = SimpleNamespace(projectShortName=Xsd_NCName('test'))
        hlist = SimpleNamespace(
            iri=Iri.fromPrefixFragment('test', 'Keywords', validate=False),
            info={},
        )
        parent_node = SimpleNamespace(
            leftIndex=Xsd_integer(10),
            rightIndex=Xsd_integer(20),
        )

        with patch('oldaplib.src.objectfactory.Project.read', return_value=project), \
             patch('oldaplib.src.objectfactory.OldapList.read', return_value=hlist), \
             patch('oldaplib.src.objectfactory.OldapListNode.read', return_value=parent_node):
            ResourceInstance.search(
                con=con,
                project='test',
                resClass='test:Codex',
                hlfilter=[HLSearchFilter('test:keyword', HListNodeRef('Keywords', 'Parent'))],
            )

        sparql = query.call_args[0][0]
        self.assertIn('?keyword skos:inScheme test:Keywords .', sparql)
        self.assertIn('(?keyword_lindex >= 10 && ?keyword_rindex <= 20)', sparql)
        self.assertNotIn('10 >= ?keyword_lindex', sparql)


class TestObjectFactory(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        project_root = find_project_root(__file__)
        cls._context = Context(name="DEFAULT")

        cls._connection = Connection(userId="rosenth",
                                     credentials="RioGrande",
                                     context_name="DEFAULT")
        cls._unpriv = Connection(userId="unknown",
                                 credentials="RioGrande",
                                 context_name="DEFAULT")
        cls._context['test'] = 'http://oldap.org/test#'
        cls._context.use('test')

        cls._connection.clear_graph(Xsd_QName('shared:shacl'))
        cls._connection.clear_graph(Xsd_QName('shared:onto'))
        cls._connection.clear_graph(Xsd_QName('test:shacl'))
        cls._connection.clear_graph(Xsd_QName('test:onto'))
        cls._connection.clear_graph(Xsd_QName('test:data'))
        cls._connection.clear_graph(Xsd_QName('oldap:admin'))

        file = project_root / 'oldaplib' / 'ontologies' / 'admin.trig'
        cls._connection.upload_turtle(file)
        #sleep(1)  # upload may take a while...

        file = project_root / 'oldaplib' / 'ontologies' / 'admin-testing.trig'
        cls._connection.upload_turtle(file)
        #sleep(1)  # upload may take a while...

        file = project_root / 'oldaplib' / 'ontologies' / 'shared.trig'
        cls._connection.upload_turtle(file)

        file = project_root / 'oldaplib' / 'testdata' / 'objectfactory_test.trig'
        cls._connection.upload_turtle(file)

        file = project_root / 'oldaplib' / 'testdata' / 'instances_test.trig'
        cls._connection.upload_turtle(file)

        user = User.read(cls._connection, "rosenth")
        user.hasRole[Xsd_QName('oldap:Unknown')] = DataPermission.DATA_UPDATE
        user.update()

        ps = Role(con=cls._connection,
                  roleId="testNoUpdate",
                  label=LangString("testNoUpdate@en"),
                  comment=LangString("Testing PermissionSet@en"),
                  definedByProject="test")
        ps.create()
        cls._tps = ps.read(con=cls._connection, roleId="testNoUpdate", definedByProject="test")

        user = User(con=cls._connection,
                    userId=Xsd_NCName("factorytestuser"),
                    familyName="FactoryTest",
                    givenName="FactoryTest",
                    email="ft@test.com",
                    credentials="Waseliwas",
                    inProject={'oldap:Test': {}},
                    hasRole={ps.iri.as_qname: DataPermission.DATA_VIEW},
                    isActive=True)
        user.create()
        cls._tuser = User.read(cls._connection, "factorytestuser")

        user = User(con=cls._connection,
                    userId=Xsd_NCName("factorytestuser2"),
                    familyName="FactoryTest2",
                    givenName="FactoryTest2",
                    email="ft2@test.com",
                    credentials="Waseliwas2",
                    inProject={'oldap:Test': {AdminPermission.ADMIN_CREATE}},
                    hasRole={ps.iri.as_qname: DataPermission.DATA_VIEW, Xsd_QName('oldap:Unknown'): DataPermission.DATA_UPDATE},
                    isActive=True)
        user.create()
        cls._tuser2 = User.read(cls._connection, "factorytestuser")

        cls._con_tuser2 = Connection(userId="factorytestuser2",
                                 credentials="Waseliwas2",
                                 context_name="DEFAULT")

        cache = CacheSingletonRedis()
        cache.clear()


    @classmethod
    def tearDownClass(cls):
        #cls._connection.clear_graph(Xsd_QName('oldaplib:admin'))
        #cls._connection.upload_turtle("oldaplib/ontologies/admin.trig")
        #sleep(1)  # upload may take a while...
        pass

    def test_constructor_only(self):
        project = Project.read(con=self._connection, projectIri_SName='test')
        factory = ResourceInstanceFactory(con=self._connection, project=project)
        Book = factory.createObjectInstance('Book')

        b = Book(title="Hitchhiker's Guide to the Galaxy",
                 author=Iri('test:DouglasAdams', validate=False),
                 pubDate="1995-09-27",
                 attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW,
                                 Xsd_QName('hyha:HyperHamletMember'): DataPermission.DATA_PERMISSIONS})
        self.assertEqual(b.title, {Xsd_string("Hitchhiker's Guide to the Galaxy")})
        self.assertEqual(b.author, {Iri('test:DouglasAdams')})
        self.assertEqual(b.pubDate, {Xsd_date("1995-09-27")})
        self.assertIsNotNone(b.creationDate)
        self.assertEqual(b.createdBy, Iri('https://orcid.org/0000-0003-1681-4036', validate=False))
        self.assertIsNotNone(b.lastModificationDate)
        self.assertEqual(b.lastModifiedBy, Iri('https://orcid.org/0000-0003-1681-4036', validate=False))
        self.assertEqual(dict(b.attachedToRole), {Xsd_QName("oldap:Unknown"): DataPermission.DATA_VIEW,
                                                      Xsd_QName("hyha:HyperHamletMember"): DataPermission.DATA_PERMISSIONS})


    def test_constructor_A(self):
        project = Project.read(con=self._connection, projectIri_SName='test')
        factory = ResourceInstanceFactory(con=self._connection, project=project)
        Book = factory.createObjectInstance('Book')

        project = Project.read(con=self._connection, projectIri_SName='test')
        factory = ResourceInstanceFactory(con=self._connection, project=project)
        Book = factory.createObjectInstance('Book')

        b = Book(title="Hitchhiker's Guide to the Galaxy",
                 author=Iri('test:DouglasAdams', validate=False),
                 pubDate="1995-09-27",
                 attachedToRole={Xsd_QName('hyha:HyperHamletMember'): DataPermission.DATA_PERMISSIONS})
        self.assertEqual(b.title, {Xsd_string("Hitchhiker's Guide to the Galaxy")})
        self.assertEqual(b.author, {Iri('test:DouglasAdams')})
        self.assertEqual(b.pubDate, {Xsd_date("1995-09-27")})
        self.assertIsNotNone(b.creationDate)
        self.assertEqual(b.createdBy, Iri('https://orcid.org/0000-0003-1681-4036', validate=False))
        self.assertIsNotNone(b.lastModificationDate)
        self.assertEqual(b.lastModifiedBy, Iri('https://orcid.org/0000-0003-1681-4036', validate=False))
        self.assertEqual(dict(b.attachedToRole), {Xsd_QName('hyha:HyperHamletMember'): DataPermission.DATA_PERMISSIONS})
        b.create()
        b2 = Book.read(con=self._connection,
                       iri=b.iri)
        self.assertEqual(b2.title, b.title)
        self.assertEqual(b2.author, b.author)
        self.assertEqual(b2.pubDate, b.pubDate)
        self.assertEqual(b2.createdBy, b.createdBy)
        self.assertEqual(b2.creationDate, b.creationDate)
        self.assertEqual(b2.lastModifiedBy, b.lastModifiedBy)
        self.assertEqual(b2.lastModificationDate, b.lastModificationDate)
        self.assertEqual(dict(b2.attachedToRole), {Xsd_QName('hyha:HyperHamletMember'): DataPermission.DATA_PERMISSIONS})

        #
        # test unprivileged access. Should return "not found"-Error!
        #
        with self.assertRaises(OldapErrorNotFound):
            b3 = Book.read(con=self._unpriv, iri=b.iri)

        Page = factory.createObjectInstance('Page')
        p1 = Page(pageDesignation="Cover",
                  pageNum=1,
                  pageDescription=LangString("Cover page of book@en", "Vorderseite des Bucheinschlags@de"),
                  pageInBook="test:Hitchhiker",
                  attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        self.assertEqual(p1.pageDesignation, {"Cover"})
        self.assertEqual(p1.pageNum, {1})
        self.assertEqual(p1.pageDescription, LangString("Cover page of book@en", "Vorderseite des Bucheinschlags@de"))
        self.assertEqual(p1.pageInBook, {"test:Hitchhiker"})
        p1.create()
        p2 = Page.read(con=self._connection, iri=p1.iri)
        self.assertEqual(p2.pageDesignation, p1.pageDesignation)
        self.assertEqual(p2.pageNum, p1.pageNum)
        self.assertEqual(p2.pageInBook, p1.pageInBook)
        self.assertEqual(p2.createdBy, p1.createdBy)
        self.assertEqual(p2.creationDate, p1.creationDate)
        self.assertEqual(p2.lastModifiedBy, p1.lastModifiedBy)
        self.assertEqual(p2.lastModificationDate, p1.lastModificationDate)

        b2.delete()
        with self.assertRaises(OldapErrorNotFound):
            tmp = Book.read(con=self._connection, iri=b2.iri)

        p2.delete()
        with self.assertRaises(OldapErrorNotFound):
            tmp = Page.read(con=self._connection, iri=p2.iri)

    def test_constructor_B(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        AllTypes = factory.createObjectInstance('AllTypes')
        at = AllTypes(stringProp=Xsd_string("A String Prop"),
                      langStringProp=LangString("A LangString@en", "Ein Sprachtext@de"),
                      booleanProp=Xsd_boolean(1),
                      decimalProp=Xsd_decimal(1.5),
                      floatProp= Xsd_float(1.5),
                      doubleProp=Xsd_double(1.5),
                      durationProp=Xsd_duration('PT2M10S'),
                      dateTimeProp=Xsd_dateTime('2001-10-26T21:32:52'),
                      dateTimeStampProp=Xsd_dateTimeStamp('2001-10-26T21:32:52Z'),
                      timeProp=Xsd_time('21:32:52+02:00'),
                      dateProp=Xsd_date(2025, 12, 31),
                      gYearMonthProp=Xsd_gYearMonth("2020-03"),
                      gYearProp=Xsd_gYear("2020"),
                      gMonthDayProp=Xsd_gMonthDay("--02-21"),
                      gDayProp=Xsd_gDay("---01"),
                      gMonthProp=Xsd_gMonth("--10"),
                      hexBinaryProp=Xsd_hexBinary("1fab17fa"),
                      base64BinaryProp=Xsd_base64Binary(base64.b64encode(b'Waseliwas soll den das sein?')),
                      anyURIProp=Xsd_anyURI('http://www.org/test'),
                      QNameProp=Xsd_QName('prefix:name'),
                      normalizedStringProp=Xsd_normalizedString("Dies ist ein string mit $onderzeichen\" und anderen Dingen"),
                      tokenProp=Xsd_token("Dies ist ein string mit $onderzeichen und anderen Dingen"),
                      languageProp=Xsd_language("de"),
                      nCNameProp=Xsd_NCName("Xsd_NCName"),
                      nMTOKENProp=Xsd_NMTOKEN(":ein.Test"),
                      iDProp=Xsd_ID("anchor"),
                      iDREFProp=Xsd_IDREF("anchor"),
                      integerProp=Xsd_integer(1),
                      nonPositiveIntegerProp=Xsd_nonPositiveInteger(-22),
                      negativeIntegerProp=Xsd_negativeInteger(-22),
                      longProp=Xsd_long(505_801),
                      intProp=Xsd_int(505_801),
                      shortProp=Xsd_short(-2024),
                      byteProp=Xsd_byte(100),
                      nonNegativeIntegerProp=Xsd_nonNegativeInteger(202_203_204),
                      unsignedLongProp=Xsd_unsignedLong(202_203_204),
                      unsignedIntProp=Xsd_unsignedInt(20200),
                      unsignedShortProp=Xsd_unsignedShort(20200),
                      unsignedByteProp=Xsd_unsignedByte(202),
                      positiveIntegerProp=Xsd_unsignedByte(202),
                      attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        self.assertEqual(at.stringProp, {Xsd_string("A String Prop")})
        self.assertEqual(at.langStringProp, LangString("A LangString@en", "Ein Sprachtext@de"))
        self.assertEqual(at.booleanProp, {Xsd_boolean(1)})
        self.assertEqual(at.decimalProp, {Xsd_decimal(1.5)})
        self.assertEqual(at.floatProp, {Xsd_float(1.5)})
        self.assertEqual(at.doubleProp, {Xsd_double(1.5)})
        self.assertEqual(at.durationProp, {Xsd_duration('PT2M10S')})
        self.assertEqual(at.dateTimeProp, {Xsd_dateTime('2001-10-26T21:32:52')})
        self.assertEqual(at.dateTimeStampProp, {Xsd_dateTimeStamp('2001-10-26T21:32:52Z')})
        self.assertEqual(at.timeProp, {Xsd_time('21:32:52+02:00')})
        self.assertEqual(at.dateProp, {Xsd_date(2025, 12, 31)})
        self.assertEqual(at.gYearMonthProp, {Xsd_gYearMonth("2020-03")})
        self.assertEqual(at.gYearProp, {Xsd_gYear("2020")})
        self.assertEqual(at.gMonthDayProp, {Xsd_gMonthDay("--02-21")})
        self.assertEqual(at.gDayProp, {Xsd_gDay("---01")})
        self.assertEqual(at.gMonthProp, {Xsd_gMonth("--10")})
        self.assertEqual(at.hexBinaryProp, {Xsd_hexBinary("1fab17fa")})
        self.assertEqual(at.base64BinaryProp, {Xsd_base64Binary(base64.b64encode(b'Waseliwas soll den das sein?'))})
        self.assertEqual(at.anyURIProp, {Xsd_anyURI('http://www.org/test')})
        self.assertEqual(at.QNameProp, {Xsd_QName('prefix:name')})
        self.assertEqual(at.normalizedStringProp,
                         {Xsd_normalizedString("Dies ist ein string mit $onderzeichen\" und anderen Dingen")})
        self.assertEqual(at.tokenProp, {Xsd_token("Dies ist ein string mit $onderzeichen und anderen Dingen")})
        self.assertEqual(at.languageProp, {Xsd_language("de")})
        self.assertEqual(at.nCNameProp, {Xsd_NCName("Xsd_NCName")})
        self.assertEqual(at.nMTOKENProp, {Xsd_NMTOKEN(":ein.Test")})
        self.assertEqual(at.iDProp, {Xsd_ID("anchor")})
        self.assertEqual(at.iDREFProp, {Xsd_IDREF("anchor")})
        self.assertEqual(at.integerProp, {Xsd_integer(1)})
        self.assertEqual(at.nonPositiveIntegerProp, {Xsd_nonPositiveInteger(-22)})
        self.assertEqual(at.negativeIntegerProp, {Xsd_negativeInteger(-22)})
        self.assertEqual(at.longProp, {Xsd_long(505_801)})
        self.assertEqual(at.intProp, {Xsd_int(505_801)})
        self.assertEqual(at.shortProp, {Xsd_short(-2024)})
        self.assertEqual(at.byteProp, {Xsd_byte(100)})
        self.assertEqual(at.nonNegativeIntegerProp, {Xsd_nonNegativeInteger(202_203_204)})
        self.assertEqual(at.negativeIntegerProp, {Xsd_negativeInteger(-22)})
        self.assertEqual(at.longProp, {Xsd_long(505_801)})
        self.assertEqual(at.intProp, {Xsd_int(505_801)})
        self.assertEqual(at.shortProp, {Xsd_short(-2024)})
        self.assertEqual(at.byteProp, {Xsd_byte(100)})
        self.assertEqual(at.unsignedLongProp, {Xsd_unsignedLong(202_203_204)})
        self.assertEqual(at.unsignedIntProp, {Xsd_unsignedInt(20200)})
        self.assertEqual(at.unsignedShortProp, {Xsd_unsignedShort(20200)})
        self.assertEqual(at.unsignedByteProp, {Xsd_unsignedByte(202)})
        self.assertEqual(at.positiveIntegerProp, {Xsd_positiveInteger(202)})
        at.create()
        at2 = AllTypes.read(con=self._connection, iri=at.iri)
        self.assertEqual(at.stringProp, at2.stringProp)
        self.assertEqual(at.langStringProp, at2.langStringProp)
        self.assertEqual(at.booleanProp, at2.booleanProp)
        self.assertEqual(at.decimalProp, at2.decimalProp)
        self.assertEqual(at.floatProp, at2.floatProp)
        self.assertEqual(at.doubleProp, at2.doubleProp)
        self.assertEqual(at.durationProp, at2.durationProp)
        self.assertEqual(at.dateTimeProp, at2.dateTimeProp)
        self.assertEqual(at.dateTimeStampProp, at2.dateTimeStampProp)
        self.assertEqual(at.timeProp, at2.timeProp)
        self.assertEqual(at.dateProp, at2.dateProp)
        self.assertEqual(at.gYearMonthProp, at2.gYearMonthProp)
        self.assertEqual(at.gYearProp, at2.gYearProp)
        self.assertEqual(at.gMonthDayProp, at2.gMonthDayProp)
        self.assertEqual(at.gDayProp, at2.gDayProp)
        self.assertEqual(at.gMonthProp, at2.gMonthProp)
        self.assertEqual(at.hexBinaryProp, at2.hexBinaryProp)
        self.assertEqual(at.base64BinaryProp, at2.base64BinaryProp)
        self.assertEqual(at.anyURIProp, at2.anyURIProp)
        self.assertEqual(at.QNameProp, at2.QNameProp)
        self.assertEqual(at.normalizedStringProp, at2.normalizedStringProp)
        self.assertEqual(at.languageProp, at2.languageProp)
        self.assertEqual(at.nCNameProp, at2.nCNameProp)
        self.assertEqual(at.nMTOKENProp, at2.nMTOKENProp)
        self.assertEqual(at.iDProp, at2.iDProp)
        self.assertEqual(at.iDREFProp, at2.iDREFProp)
        self.assertEqual(at.integerProp, at2.integerProp)
        self.assertEqual(at.nonPositiveIntegerProp, at2.nonPositiveIntegerProp)
        self.assertEqual(at.negativeIntegerProp, at2.negativeIntegerProp)
        self.assertEqual(at.longProp, at2.longProp)
        self.assertEqual(at.intProp, at2.intProp)
        self.assertEqual(at.shortProp, at2.shortProp)
        self.assertEqual(at.byteProp, at2.byteProp)
        self.assertEqual(at.nonNegativeIntegerProp, at2.nonNegativeIntegerProp)
        self.assertEqual(at.negativeIntegerProp, at2.negativeIntegerProp)
        self.assertEqual(at.longProp, at2.longProp)
        self.assertEqual(at.intProp, at2.intProp)
        self.assertEqual(at.shortProp, at2.shortProp)
        self.assertEqual(at.byteProp, at2.byteProp)
        self.assertEqual(at.unsignedLongProp, at2.unsignedLongProp)
        self.assertEqual(at.unsignedIntProp, at2.unsignedIntProp)
        self.assertEqual(at.unsignedShortProp, at2.unsignedShortProp)
        self.assertEqual(at.unsignedByteProp, at2.unsignedByteProp)
        self.assertEqual(at.positiveIntegerProp, at2.positiveIntegerProp)

    def test_constructor_C(self):
        factory = ResourceInstanceFactory(con=self._con_tuser2, project='test')
        context = Context(name=self._con_tuser2.context_name)
        Book = factory.createObjectInstance('Book')

        b = Book(title="History of Time",
                 author=[Iri('test:AlbertEinstein', validate=False), Iri('test:JohnWick', validate=False)],
                 pubDate="1995-09-27")
        b.create()
        self.assertEqual(dict(b.attachedToRole), {Xsd_QName("oldap:Unknown"): DataPermission.DATA_UPDATE,
                                                  Xsd_QName("test:testNoUpdate"): DataPermission.DATA_VIEW})


        b.delete()

    def test_constructor_D(self):
        dm = DataModel.read(con=self._connection, project='test')
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Cat = factory.createObjectInstance('Cat')

        mycat = Cat(name="Fluffy", subName="Fluffy the Cat")
        mycat.create()

    def test_create_from_shared(self):
        dm = DataModel.read(con=self._connection, project='test')
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        MO = factory.createObjectInstance('shared:MediaObject')
        mo = MO(originalName='Cat.tif',
                type='dcmitype:StillImage',
                mediaAccessMode='local',
                originalMimeType='image/tiff',
                serverUrl='http://iiif.oldap.org/iiif/3/',
                assetId='cat.tif',
                path='test',
                protocol='iiif',
                derivativeName='iiif.tif',
                attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        mo.create()
        data = ResourceInstance.read_data(con=self._connection, iri=mo.iri, projectShortName='test')
        self.assertEqual(data[Xsd_QName("oldap:attachedToRole")], {Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        self.assertEqual(data[Xsd_QName("shared:mediaAccessMode")], ['local'])
        self.assertEqual(data[Xsd_QName("shared:originalName")], ['Cat.tif'])
        self.assertEqual(data[Xsd_QName("shared:originalMimeType")], ['image/tiff'])
        self.assertEqual(data[Xsd_QName("shared:serverUrl")], ['http://iiif.oldap.org/iiif/3/'])
        self.assertEqual(data[Xsd_QName("shared:assetId")], ['cat.tif'])
        self.assertEqual(data[Xsd_QName("shared:derivativeName")], ['iiif.tif'])
        mo.delete()

    def test_archive_unit_reference_tree_crud_and_search(self):
        """Exercise the archive tree and optional description metadata via generic CRUD."""
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        ArchiveUnit = factory.createObjectInstance('shared:ArchiveUnit')
        attached_to_role = {Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW}
        created_iris = []

        def create_unit(*, title, level, identifier, parent=None, position=None,
                        temporal=None, material_extent=None, record_creators=None,
                        provenance=None, conditions_of_access=None, about=None):
            """Create one node of the small technical archive reference tree."""
            values = {
                'schema:name': LangString(f'{title}@en'),
                'shared:archiveLevel': Iri(level),
                'schema:identifier': identifier,
                'attachedToRole': attached_to_role,
            }
            if parent is not None:
                values['shared:parentArchiveUnit'] = parent.iri
            if position is not None:
                values['schema:position'] = position
            if temporal is not None:
                values['dcterms:temporal'] = temporal
            if material_extent is not None:
                values['schema:materialExtent'] = material_extent
            if record_creators:
                values['dcterms:creator'] = record_creators
            if provenance is not None:
                values['dcterms:provenance'] = provenance
            if conditions_of_access is not None:
                values['schema:conditionsOfAccess'] = conditions_of_access
            if about:
                values['schema:about'] = about
            unit = ArchiveUnit(**values)
            unit.create()
            created_iris.append(unit.iri)
            return unit

        try:
            fonds = create_unit(title='Technical reference fonds',
                                level='shared:Fonds',
                                identifier='REF',
                                temporal=Dating('1911', '2025'),
                                material_extent=LangString('12 boxes and 1.8 linear metres@en'),
                                record_creators={Iri('test:DouglasAdams')},
                                provenance=LangString('Transferred by the record creator in 2024@en'),
                                conditions_of_access=LangString('Available by appointment@en'),
                                about={Iri('test:DouglasAdams')})
            series = create_unit(title='Minutes',
                                 level='shared:Series',
                                 identifier='REF-01',
                                 parent=fonds,
                                 position=1)
            file = create_unit(title='Committee minutes',
                               level='shared:File',
                               identifier='REF-01-01',
                               parent=series,
                               position=1)
            item_1970 = create_unit(title='Committee minutes 1970',
                                    level='shared:Item',
                                    identifier='REF-01-01-001',
                                    parent=file,
                                    position=1)
            item_1971 = create_unit(title='Committee minutes 1971',
                                    level='shared:Item',
                                    identifier='REF-01-01-002',
                                    parent=file,
                                    position=2)

            loaded_fonds = factory.read(fonds.iri)
            self.assertIsNone(loaded_fonds.get(Xsd_QName('shared:parentArchiveUnit')))
            self.assertEqual(loaded_fonds[Xsd_QName('dcterms:temporal')],
                             Dating('1911', '2025'))
            self.assertEqual(loaded_fonds[Xsd_QName('schema:materialExtent')],
                             LangString('12 boxes and 1.8 linear metres@en'))
            self.assertEqual(loaded_fonds[Xsd_QName('dcterms:creator')],
                             {Iri('test:DouglasAdams')})
            self.assertEqual(loaded_fonds[Xsd_QName('dcterms:provenance')],
                             LangString('Transferred by the record creator in 2024@en'))
            self.assertEqual(loaded_fonds[Xsd_QName('schema:conditionsOfAccess')],
                             LangString('Available by appointment@en'))
            self.assertEqual(loaded_fonds[Xsd_QName('schema:about')],
                             {Iri('test:DouglasAdams')})

            loaded_item = factory.read(item_1970.iri)
            self.assertEqual(loaded_item[Xsd_QName('schema:name')],
                             LangString('Committee minutes 1970@en'))
            self.assertEqual(loaded_item[Xsd_QName('shared:archiveLevel')],
                             {Iri('shared:Item')})
            self.assertEqual(loaded_item[Xsd_QName('shared:parentArchiveUnit')],
                             {file.iri})

            loaded_item.description = LangString('Digitised committee minutes@en')
            loaded_item.update()
            updated_item = factory.read(item_1970.iri)
            self.assertEqual(updated_item.description,
                             LangString('Digitised committee minutes@en'))

            children = ResourceInstance.search(
                con=self._connection,
                project='test',
                resClass='shared:ArchiveUnit',
                includeProperties={
                    Xsd_QName('schema:name'),
                    Xsd_QName('shared:archiveLevel'),
                    Xsd_QName('schema:position'),
                },
                filter=[
                    SearchFilter('shared:parentArchiveUnit', CompOp.EQ, file.iri),
                    LogicOp.AND,
                    SearchFilter('shared:archiveLevel', CompOp.EQ, Iri('shared:Item')),
                ],
                sortBy=[SortBy('schema:position', SortDir.asc)],
            )
            self.assertEqual([result['iri'] for result in children],
                             [item_1970.iri, item_1971.iri])
            self.assertTrue(all({str(level) for level in result['shared:archiveLevel']} == {'shared:Item'}
                                for result in children))

            item_1971.delete()
            created_iris.remove(item_1971.iri)
            with self.assertRaises(OldapErrorNotFound):
                factory.read(item_1971.iri)
        finally:
            # Remove children before parents because incoming references protect
            # non-empty archive units from deletion.
            for iri in reversed(created_iris):
                try:
                    factory.read(iri).delete()
                except OldapErrorNotFound:
                    pass

    def test_archive_tree_path_and_cycle_safe_move(self):
        """Load an ancestor path and move a node without permitting cycles."""
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        ArchiveUnit = factory.createObjectInstance('shared:ArchiveUnit')
        tree = ArchiveTree(con=self._connection, project='test')
        created_iris = []

        def create_unit(title, level, parent=None, position=None):
            values = {
                'schema:name': LangString(f'{title}@en'),
                'shared:archiveLevel': Iri(level),
                'attachedToRole': {Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW},
            }
            if parent is not None:
                values['shared:parentArchiveUnit'] = parent.iri
            if position is not None:
                values['schema:position'] = position
            unit = ArchiveUnit(**values)
            unit.create()
            created_iris.append(unit.iri)
            return unit

        try:
            fonds = create_unit('Move test fonds', 'shared:Fonds')
            series = create_unit('Move test series', 'shared:Series', fonds, 1)
            file = create_unit('Move test file', 'shared:File', series, 1)

            self.assertEqual(
                [unit.iri for unit in tree.path_to_root(file.iri)],
                [fonds.iri, series.iri, file.iri],
            )

            with self.assertRaises(OldapErrorInUse):
                series.delete()

            moved = tree.move(file.iri, fonds.iri, position=2)
            self.assertEqual(moved[Xsd_QName('shared:parentArchiveUnit')], {fonds.iri})
            self.assertEqual(moved[Xsd_QName('schema:position')], {Xsd_integer(2)})
            self.assertEqual(
                [unit.iri for unit in tree.path_to_root(file.iri)],
                [fonds.iri, file.iri],
            )

            with self.assertRaises(OldapErrorInconsistency):
                tree.move(fonds.iri, file.iri)

            tree.move(file.iri, None, position=None)
            root_file = factory.read(file.iri)
            self.assertIsNone(root_file.get(Xsd_QName('shared:parentArchiveUnit')))
            self.assertIsNone(root_file.get(Xsd_QName('schema:position')))
        finally:
            for iri in reversed(created_iris):
                try:
                    factory.read(iri).delete()
                except OldapErrorNotFound:
                    pass

    def test_transform_mediaobject_keeps_iri_and_base_properties(self):
        transaction_hooks = []
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        ArchiveUnit = factory.createObjectInstance('shared:ArchiveUnit')
        archive_unit = ArchiveUnit(name=LangString("Transformation target@en"),
                                   archiveLevel='shared:Item',
                                   attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_UPDATE})
        archive_unit.create()
        MediaObject = factory.createObjectInstance('shared:MediaObject')
        media = MediaObject(originalName='TransformCat.tif',
                            type='dcmitype:StillImage',
                            mediaAccessMode='local',
                            originalMimeType='image/tiff',
                            serverUrl='http://iiif.oldap.org/iiif/3/',
                            assetId='transform-cat',
                            path='test',
                            protocol='iiif',
                            derivativeName='iiif.tif',
                            attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        media.create()

        loaded = factory.read(media.iri)
        transformed = loaded.transform_class('test:MediaLibraryEntry',
                                             preserve_class='shared:MediaObject',
                                             expected_source_class='shared:MediaObject',
                                             properties={'test:caption': 'Ready for archive'},
                                             attached_to_role={'oldap:Unknown': 'DATA_DELETE'},
                                             link_from_iri=archive_unit.iri,
                                             link_from_property='shared:hasMediaObject',
                                             before_commit=lambda connection: transaction_hooks.append(connection))

        self.assertEqual(transformed.iri, media.iri)
        self.assertEqual(transaction_hooks, [self._connection])
        data = ResourceInstance.read_data(con=self._connection, iri=media.iri, projectShortName='test')
        self.assertEqual(set(data['rdf:type']), {Xsd_QName('oldap:Thing'),
                                                 Xsd_QName('shared:MediaObject'),
                                                 Xsd_QName('test:MediaLibraryEntry')})
        self.assertEqual(data[Xsd_QName('shared:mediaAccessMode')], ['local'])
        self.assertEqual(data[Xsd_QName('shared:assetId')], ['transform-cat'])
        self.assertEqual(data[Xsd_QName('shared:originalName')], ['TransformCat.tif'])
        self.assertEqual(data[Xsd_QName('test:caption')], ['Ready for archive'])
        self.assertEqual(data[Xsd_QName('oldap:attachedToRole')], {Xsd_QName('oldap:Unknown'): DataPermission.DATA_DELETE})
        linked_unit = factory.read(archive_unit.iri)
        self.assertEqual(linked_unit[Xsd_QName('shared:hasMediaObject')], {media.iri})

        linked_unit.delete()
        transformed.delete()

    def test_before_commit_failure_aborts_resource_transform(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        MediaObject = factory.createObjectInstance('shared:MediaObject')
        media = MediaObject(originalName='TransformRollback.tif',
                            type='dcmitype:StillImage',
                            mediaAccessMode='local',
                            originalMimeType='image/tiff',
                            serverUrl='http://iiif.oldap.org/iiif/3/',
                            assetId='transform-rollback',
                            path='test',
                            protocol='iiif',
                            derivativeName='iiif.tif',
                            attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        media.create()

        def reject(_connection):
            raise RuntimeError("transaction side effect failed")

        with self.assertRaises(RuntimeError):
            factory.read(media.iri).transform_class(
                'test:MediaLibraryEntry',
                preserve_class='shared:MediaObject',
                expected_source_class='shared:MediaObject',
                properties={'test:caption': 'Must roll back'},
                before_commit=reject,
            )

        data = ResourceInstance.read_data(
            con=self._connection,
            iri=media.iri,
            projectShortName='test',
        )
        self.assertIn(Xsd_QName('shared:MediaObject'), set(data['rdf:type']))
        self.assertNotIn(Xsd_QName('test:MediaLibraryEntry'), set(data['rdf:type']))
        self.assertNotIn(Xsd_QName('test:caption'), data)
        factory.read(media.iri).delete()

    def test_read_A(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Book = factory.createObjectInstance('Book')
        b = Book(title="The Life and Times of Scrooge",
                 author="test:TuomasHolopainen",
                 pubDate="2001-01-01",
                 grantsPermission=Iri('oldap:GenericView'))
        b.create()
        data = ResourceInstance.read_data(con=self._connection, iri=b.iri, projectShortName='test')
        self.assertEqual(set(data['rdf:type']), {Xsd_QName("test:Book"), Xsd_QName("oldap:Thing")})
        self.assertEqual(data['test:title'], ['The Life and Times of Scrooge'])
        self.assertEqual(data['test:author'], ['test:TuomasHolopainen'])

        b.delete()

    def test_read_B(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Book = factory.createObjectInstance('Book')
        b = Book(title="The Life and Times of Scrooge",
                 author="test:TuomasHolopainen",
                 pubDate="2001-01-01")
        b.create()
        bb = factory.read(iri=b.iri)
        self.assertEqual(bb.name, "test:Book")
        self.assertEqual(bb.title, {Xsd_string("The Life and Times of Scrooge")})
        self.assertEqual(bb.author, {Iri("test:TuomasHolopainen")})
        jsonobj = bb.toJsonObject()
        self.assertEqual(jsonobj['test:author'], ['test:TuomasHolopainen'])
        self.assertEqual(jsonobj['test:pubDate'], ['2001-01-01'])
        self.assertEqual(jsonobj['test:title'], ['The Life and Times of Scrooge'])

    def test_read_C(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Book = factory.createObjectInstance('Book')
        b = Book(title="The Life and Times of Scrooge",
                 author="test:TuomasHolopainen",
                 pubDate="2001-01-01",
                 grantsPermission=Iri('oldap:GenericView'))
        b.create()
        bb = Book.read(con=self._connection, iri=b.iri)
        self.assertEqual(bb.name, "test:Book")
        self.assertEqual(bb.title, {Xsd_string("The Life and Times of Scrooge")})
        self.assertEqual(bb.author, {Iri("test:TuomasHolopainen")})
        jsonobj = bb.toJsonObject()
        self.assertEqual(jsonobj['test:author'], ['test:TuomasHolopainen'])
        self.assertEqual(jsonobj['test:pubDate'], ['2001-01-01'])
        self.assertEqual(jsonobj['test:title'], ['The Life and Times of Scrooge'])

        bb.delete()

    def test_read_dating_fixture(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex.read(con=self._connection, iri=Iri("urn:uuid:8dd6b1aa-3f40-4c0c-908d-c8e5da114201", validate=False))

        self.assertEqual(codex.name, "test:Codex")
        self.assertEqual(codex.title, {Xsd_string("Codex Aureus")})
        self.assertIsInstance(codex.writtenAt, Dating)
        self.assertEqual(codex.writtenAt._datePrecision, DatePrecision.CENTURY)
        self.assertEqual(str(codex.writtenAt), "1200-01-01 - 1299-12-31 (GREGORIAN, CENTURY)")

        data = ResourceInstance.read_data(con=self._connection, iri=codex.iri, projectShortName='test')
        self.assertIsInstance(data['test:writtenAt'][0], Dating)
        self.assertEqual(data['test:writtenAt'][0]._datePrecision, DatePrecision.CENTURY)
        self.assertEqual(str(data['test:writtenAt'][0]), "1200-01-01 - 1299-12-31 (GREGORIAN, CENTURY)")

    def test_create_read_dating_from_object(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        written_at = Dating((1200,), (1299,), verbatimDate="thirteenth century", datePrecision=DatePrecision.CENTURY)
        codex = Codex(title="Codex Manesse", writtenAt=written_at)
        codex.create()

        codex2 = Codex.read(con=self._connection, iri=codex.iri)
        self.assertEqual(codex2.title, {Xsd_string("Codex Manesse")})
        self.assertIsInstance(codex2.writtenAt, Dating)
        self.assertEqual(codex2.writtenAt._datePrecision, DatePrecision.CENTURY)
        self.assertEqual(str(codex2.writtenAt), "1200-01-01 - 1299-12-31 (GREGORIAN, CENTURY)")

    def test_create_read_dating_from_string(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex(title="Codex Calixtinus", writtenAt="1140")
        codex.create()

        codex2 = factory.read(iri=codex.iri)
        self.assertEqual(codex2.title, {Xsd_string("Codex Calixtinus")})
        self.assertIsInstance(codex2.writtenAt, Dating)
        self.assertEqual(codex2.writtenAt._datePrecision, DatePrecision.YEAR)
        self.assertEqual(str(codex2.writtenAt), "1140-01-01 - 1140-12-31 (GREGORIAN, YEAR)")

    def test_create_read_dating_from_tuple(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex(title="Codex Leicester", writtenAt=(1510,))
        codex.create()

        codex2 = Codex.read(con=self._connection, iri=codex.iri)
        self.assertEqual(codex2.title, {Xsd_string("Codex Leicester")})
        self.assertIsInstance(codex2.writtenAt, Dating)
        self.assertEqual(codex2.writtenAt._datePrecision, DatePrecision.YEAR)
        self.assertEqual(str(codex2.writtenAt), "1510-01-01 - 1510-12-31 (GREGORIAN, YEAR)")

    def test_create_read_dating_from_tuple2(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex(title="Codex Sinaiticus",
                      writtenAt=Dating((400,), (499,), verbatimDate="fourth century", datePrecision=DatePrecision.CENTURY))
        codex.create()
        data = ResourceInstance.read_data(con=self._connection, iri=codex.iri, projectShortName='test')
        pprint(data)

    def test_replace_dating_value_keeps_iri(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex(title="Codex Mutabilis", writtenAt="1140")
        codex.create()

        codex2 = Codex.read(con=self._connection, iri=codex.iri)
        old_dating_iri = codex2.writtenAt.iri
        codex2.writtenAt = Dating("1150")
        transaction_hooks = []
        codex2.update(before_commit=lambda connection: transaction_hooks.append(connection))

        codex3 = Codex.read(con=self._connection, iri=codex.iri)
        self.assertEqual(transaction_hooks, [self._connection])
        self.assertEqual(codex3.writtenAt.iri, old_dating_iri)
        self.assertEqual(codex3.writtenAt._datePrecision, DatePrecision.YEAR)
        self.assertEqual(str(codex3.writtenAt), "1150-01-01 - 1150-12-31 (GREGORIAN, YEAR)")

    def test_before_commit_failure_aborts_resource_update_and_delete(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Book = factory.createObjectInstance('Book')
        book = Book(title="Before commit", author="test:TuomasHolopainen",
                    pubDate="2001-01-01", grantsPermission=Iri('oldap:GenericView'))
        book.create()

        loaded = factory.read(book.iri)
        loaded.title = "Must roll back"

        def reject(_connection):
            raise RuntimeError("transaction side effect failed")

        with self.assertRaises(RuntimeError):
            loaded.update(before_commit=reject)
        self.assertEqual(factory.read(book.iri).title, {Xsd_string("Before commit")})

        with self.assertRaises(RuntimeError):
            factory.read(book.iri).delete(before_commit=reject)
        self.assertEqual(factory.read(book.iri).title, {Xsd_string("Before commit")})
        factory.read(book.iri).delete()

    def test_delete_optional_dating_with_none(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex(title="Codex Deletabilis", writtenAt="1140", optionalDating="1200")
        codex.create()

        codex2 = Codex.read(con=self._connection, iri=codex.iri)
        optional_iri = codex2.optionalDating.iri
        codex2.optionalDating = None
        codex2.update()

        data = ResourceInstance.read_data(con=self._connection, iri=codex.iri, projectShortName='test')
        self.assertNotIn('test:optionalDating', data)

        context = Context(name=self._connection.context_name)
        sparql = context.sparql_context
        sparql += f'ASK {{ GRAPH test:data {{ {optional_iri.toRdf} ?p ?o . }} }}'
        self.assertFalse(self._connection.query(sparql)['boolean'])

    def test_delete_optional_dating_with_del(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        codex = Codex(title="Codex Delendus", writtenAt="1140", optionalDating="1200")
        codex.create()

        codex2 = Codex.read(con=self._connection, iri=codex.iri)
        del codex2.optionalDating
        codex2.update()

        data = ResourceInstance.read_data(con=self._connection, iri=codex.iri, projectShortName='test')
        self.assertNotIn('test:optionalDating', data)

    def test_delete_dating_referenced_by_external_before_fails(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        target = Codex(title="Codex Target", writtenAt="1140", optionalDating="1200")
        target.create()

        target2 = Codex.read(con=self._connection, iri=target.iri)
        referring = Codex(title="Codex Referring",
                          writtenAt=Dating("1300", before={Dating("1250", before={target2.optionalDating})}))
        referring.create()

        target3 = Codex.read(con=self._connection, iri=target.iri)
        target3.optionalDating = None
        with self.assertRaises(OldapErrorInUse):
            target3.update()

    def test_search_dating_filters(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        Codex(title="Search Dating Before", writtenAt="1100").create()
        Codex(title="Search Dating Overlap", writtenAt="1250").create()
        Codex(title="Search Dating After", writtenAt="1400").create()

        title_filter = SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('Search Dating'))
        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[title_filter,
                                              LogicOp.AND,
                                              SearchFilter('test:writtenAt', CompOp.OVERLAPS,
                                                           Dating((1200,), (1299,), datePrecision=DatePrecision.CENTURY))])
        self.assertEqual({str(x['test:title'][0]) for x in res}, {'Search Dating Overlap'})

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[title_filter,
                                              LogicOp.AND,
                                              SearchFilter('test:writtenAt', CompOp.BEFORE, Dating("1200"))])
        self.assertEqual({str(x['test:title'][0]) for x in res}, {'Search Dating Before'})

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[title_filter,
                                              LogicOp.AND,
                                              SearchFilter('test:writtenAt', CompOp.AFTER, Dating("1300"))])
        self.assertEqual({str(x['test:title'][0]) for x in res}, {'Search Dating After'})

    def test_search_boolean_filters(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')

        SetterTester(stringSetter="Search Boolean True",
                     langStringSetter=["Search Boolean Lang@de"],
                     langStringSetter2=["Search Boolean Lang 2@de"],
                     booleanSetter=True,
                     decimalSetter=Xsd_decimal("1.11"),
                     attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW}).create()

        SetterTester(stringSetter="Search Boolean False",
                     langStringSetter=["Search Boolean Lang@de"],
                     langStringSetter2=["Search Boolean Lang 2@de"],
                     booleanSetter=False,
                     decimalSetter=Xsd_decimal("2.22"),
                     attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW}).create()

        title_filter = SearchFilter('test:stringSetter', CompOp.CONTAINS, Xsd_string('Search Boolean'))

        res_true = ResourceInstance.search(con=self._connection,
                                           project='test',
                                           resClass='test:SetterTester',
                                           includeProperties={Xsd_QName('test:stringSetter'),
                                                              Xsd_QName('test:booleanSetter')},
                                           filter=[title_filter,
                                                   LogicOp.AND,
                                                   SearchFilter('test:booleanSetter', CompOp.EQ, Xsd_boolean(True))])
        self.assertEqual({str(x['test:stringSetter'][0]) for x in res_true}, {'Search Boolean True'})
        self.assertEqual(res_true[0]['test:booleanSetter'][0], Xsd_boolean(True))

        res_false = ResourceInstance.search(con=self._connection,
                                            project='test',
                                            resClass='test:SetterTester',
                                            includeProperties={Xsd_QName('test:stringSetter'),
                                                               Xsd_QName('test:booleanSetter')},
                                            filter=[title_filter,
                                                    LogicOp.AND,
                                                    SearchFilter('test:booleanSetter', CompOp.EQ, Xsd_boolean(False))])
        self.assertEqual({str(x['test:stringSetter'][0]) for x in res_false}, {'Search Boolean False'})
        self.assertEqual(res_false[0]['test:booleanSetter'][0], Xsd_boolean(False))

    def test_search_sort_by_dating_explicit_kind(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        Codex(title="Sort Dating A", writtenAt="1300").create()
        Codex(title="Sort Dating B", writtenAt="1100").create()
        Codex(title="Sort Dating C", writtenAt="1200").create()

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('Sort Dating'))],
                                      sortBy=[SortBy('test:writtenAt', SortDir.asc, SortKind.DATING)])
        self.assertEqual([str(x['test:title'][0]) for x in res], ['Sort Dating B', 'Sort Dating C', 'Sort Dating A'])

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('Sort Dating'))],
                                      sortBy=[SortBy('test:writtenAt', SortDir.desc, SortKind.DATING)])
        self.assertEqual([str(x['test:title'][0]) for x in res], ['Sort Dating A', 'Sort Dating C', 'Sort Dating B'])

    def test_search_sort_by_dating_keeps_unbound_values_last(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        Codex(title="Sort Optional Dating A", writtenAt="1300", optionalDating="1300").create()
        Codex(title="Sort Optional Dating B", writtenAt="1100").create()
        Codex(title="Sort Optional Dating C", writtenAt="1200", optionalDating="1200").create()

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('Sort Optional Dating'))],
                                      sortBy=[SortBy('test:optionalDating', SortDir.asc, SortKind.DATING)])
        self.assertEqual([str(x['test:title'][0]) for x in res],
                         ['Sort Optional Dating C', 'Sort Optional Dating A', 'Sort Optional Dating B'])

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('Sort Optional Dating'))],
                                      sortBy=[SortBy('test:optionalDating', SortDir.desc, SortKind.DATING)])
        self.assertEqual([str(x['test:title'][0]) for x in res],
                         ['Sort Optional Dating A', 'Sort Optional Dating C', 'Sort Optional Dating B'])

    def test_search_sort_by_dating_auto_from_filter(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Codex = factory.createObjectInstance('Codex')
        Codex(title="Auto Dating A", writtenAt="1300").create()
        Codex(title="Auto Dating B", writtenAt="1100").create()
        Codex(title="Auto Dating C", writtenAt="1200").create()

        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Codex',
                                      includeProperties={Xsd_QName('test:title')},
                                      filter=[SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('Auto Dating')),
                                              LogicOp.AND,
                                              SearchFilter('test:writtenAt', CompOp.OVERLAPS,
                                                           Dating("1000-01-01", "1400-12-31"))],
                                      sortBy=[SortBy('test:writtenAt')])
        self.assertEqual([str(x['test:title'][0]) for x in res], ['Auto Dating B', 'Auto Dating C', 'Auto Dating A'])

    def test_search_without_filter_requires_resclass(self):
        with self.assertRaises(OldapErrorValue):
            ResourceInstance.search(con=self._connection, project='test')

    def test_search_without_filter_lists_resclass_resources(self):
        res = ResourceInstance.search(con=self._connection,
                                      project='test',
                                      resClass='test:Sort',
                                      includeProperties={Xsd_QName('test:aString'), Xsd_QName('test:aLangstring')},
                                      sortBy=[SortBy(Xsd_QName('oldap:creationDate'), SortDir.asc)])
        self.assertEqual(len(res), 3)
        self.assertEqual(res[0]['iri'], Xsd_QName('test:Item1'))
        self.assertEqual(res[1]['iri'], Xsd_QName('test:Item2'))
        self.assertEqual(res[2]['iri'], Xsd_QName('test:Item3'))
        for row in res:
            self.assertIsNotNone(row['test:aString'])
            self.assertIsNotNone(row['test:aLangstring'])

    def test_search_linked_resource_filter_by_book_title(self):
        res = ResourceInstance.search(
            con=self._connection,
            project='test',
            resClass='test:Page',
            includeProperties={Xsd_QName('test:pageDesignation'), Xsd_QName('test:pageNum')},
            filter=[
                LinkedResourceSearchFilter(
                    linkProp='test:pageInBook',
                    linkedClass='test:Book',
                    prop='test:title',
                    op=CompOp.CONTAINS,
                    value=Xsd_string('tQh5OAgXOaK5'),
                    checkLinkedPermissions=True,
                )
            ],
            sortBy=[SortBy('test:pageNum')],
        )

        self.assertEqual([int(x['test:pageNum'][0]) for x in res], [1, 2, 3, 4])

    def test_search_linked_resource_permission_check_filters_linked_resource(self):
        public_linked_result = ResourceInstance.search(
            con=self._connection,
            project='test',
            resClass='test:Book',
            includeProperties={Xsd_QName('test:title')},
            filter=[
                SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('tQh5OAgXOaK5')),
                LogicOp.AND,
                LinkedResourceSearchFilter(
                    linkProp='test:author',
                    linkedClass='test:Person',
                    prop='schema:familyName',
                    op=CompOp.EQ,
                    value=Xsd_string('Adams'),
                    checkLinkedPermissions=False,
                )
            ],
        )
        protected_linked_result = ResourceInstance.search(
            con=self._connection,
            project='test',
            resClass='test:Book',
            includeProperties={Xsd_QName('test:title')},
            filter=[
                SearchFilter('test:title', CompOp.CONTAINS, Xsd_string('tQh5OAgXOaK5')),
                LogicOp.AND,
                LinkedResourceSearchFilter(
                    linkProp='test:author',
                    linkedClass='test:Person',
                    prop='schema:familyName',
                    op=CompOp.EQ,
                    value=Xsd_string('Adams'),
                    checkLinkedPermissions=True,
                )
            ],
        )

        self.assertEqual(len(public_linked_result), 1)
        self.assertEqual(protected_linked_result, [])

    def test_hlist_node_ref_structured(self):
        node = HListNodeRef('StoryKeywords', 'ObjekteUndSammlungen', validate=True)
        self.assertEqual(str(node), 'StoryKeywords:ObjekteUndSammlungen')
        self.assertEqual(str(node.as_qname), 'L-StoryKeywords:ObjekteUndSammlungen')

        legacy_internal = HListNode('L-StoryKeywords:ObjekteUndSammlungen', validate=True)
        self.assertEqual(legacy_internal.listId, 'StoryKeywords')
        self.assertEqual(legacy_internal.nodeId, 'ObjekteUndSammlungen')

        hlf = HLSearchFilter('fasnacht:storyKeywords', node)
        self.assertEqual(str(hlf.node.listId), 'StoryKeywords')
        self.assertEqual(str(hlf.node.nodeId), 'ObjekteUndSammlungen')

    def test_read_D(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        b = SetterTester(stringSetter="This is a test string",
                         langStringSetter=["C'est un string de test@fr", "Dies ist eine Testzeichenkette@de"],
                         langStringSetter2=["gagagagag@de"],
                         decimalSetter=Xsd_decimal(3.14),
                         integerSetter={20200, 30300},
                         attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        b.create()
        bb = SetterTester.read(con=self._connection, iri=b.iri)
        self.assertEqual(bb.name, "test:SetterTester")
        self.assertEqual(bb.stringSetter, {Xsd_string("This is a test string")})
        print(type(bb.langStringSetter).__name__)
        print(bb.langStringSetter)
        # self.assertEqual(bb.author, {Iri("test:TuomasHolopainen")})
        # jsonobj = bb.toJsonObject()
        # self.assertEqual(jsonobj['test:author'], ['test:TuomasHolopainen'])
        # self.assertEqual(jsonobj['test:pubDate'], ['2001-01-01'])
        # self.assertEqual(jsonobj['test:title'], ['The Life and Times of Scrooge'])

        bb.delete()

    def test_value_setter(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("This is a test string@de"),
                            langStringSetter2=LangString("This is a test string2@de"),
                            decimalSetter=Xsd_decimal(3.14),
                            integerSetter={20200, 30300},
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj2 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.stringSetter, obj2.stringSetter)
        self.assertEqual(obj1.langStringSetter, obj2.langStringSetter)
        self.assertIsNone(obj2.booleanSetter)
        self.assertEqual(obj1.decimalSetter, obj2.decimalSetter)
        self.assertEqual(obj1.integerSetter, obj2.integerSetter)

        #obj3 = SetterTester.read(con=self._connection, project='test', iri=obj1.iri)
        with self.assertRaises(OldapErrorValue):
            obj2.stringSetter = {"This is not a statement!", "One value too much"}
        with self.assertRaises(OldapErrorValue):
            obj2.langStringSetter = LangString("In Deutsch@de", "In Italiano@it")
        with self.assertRaises(OldapErrorValue):
            obj2.decimalSetter = {Xsd_decimal(3.14159), Xsd_decimal(2.71828), Xsd_decimal(1.61803), Xsd_decimal(1.0)}
        with self.assertRaises(OldapErrorValue):
            obj2.decimalSetter = None

        obj2.stringSetter = "This is not a statement!"
        obj2.langStringSetter = LangString("In Deutsch@de", "En Français@fr")
        obj2.booleanSetter = True
        obj2.decimalSetter = {Xsd_decimal(3.14159), Xsd_decimal(2.71828), Xsd_decimal(1.61803)}
        obj2.integerSetter = None
        self.assertEqual(obj2.stringSetter, {"This is not a statement!"})
        self.assertEqual(obj2.langStringSetter, LangString("In Deutsch@de", "En Français@fr"))
        self.assertTrue(obj2.booleanSetter)
        self.assertEqual(obj2.decimalSetter, {Xsd_decimal(3.14159), Xsd_decimal(2.71828), Xsd_decimal(1.61803)})
        self.assertFalse(obj2.integerSetter)

        expected_cs = {
            Iri("test:stringSetter"): AttributeChange(old_value={Xsd_string("This is a test string")}, action=Action.REPLACE),
            Iri("test:decimalSetter"): AttributeChange(old_value={Xsd_decimal(3.14)}, action=Action.REPLACE),
            Iri("test:langStringSetter"): AttributeChange(old_value=LangString("This is a test string@de"), action=Action.REPLACE),
            Iri("test:booleanSetter"): AttributeChange(old_value=None, action=Action.CREATE),
            Iri("test:integerSetter"): AttributeChange(old_value={20200, 30300}, action=Action.DELETE)}
        self.assertEqual(obj2.changeset, expected_cs)

        obj2.update()
        obj2 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj2.stringSetter, {"This is not a statement!"})
        self.assertEqual(obj2.langStringSetter, LangString("In Deutsch@de", "En Français@fr"))
        self.assertTrue(obj2.booleanSetter)
        self.assertEqual(obj2.decimalSetter, {Xsd_decimal(3.14159), Xsd_decimal(2.71828), Xsd_decimal(1.61803)})
        self.assertFalse(obj2.integerSetter)

        obj2.delete()

    def test_value_modifier_A(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr", "Dies ist eine Test-Zeichenkette@de"),
                            langStringSetter2=LangString("C'est un teste2@fr", "Dies ist eine Test-Zeichenkette2@de"),
                            decimalSetter=Xsd_decimal(3.14),
                            integerSetter={-10, 20},
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1.langStringSetter[Language.FR] = "Qu'est-ce que c'est?"
        obj1.integerSetter.add(42)
        obj1.integerSetter.discard(-10)
        obj1.booleanSetter = False
        with self.assertRaises(OldapErrorValue):
            obj1.stringSetter.pop()
        with self.assertRaises(OldapErrorValue):
            del obj1.stringSetter
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.stringSetter, {"This is a test string"})
        self.assertEqual(obj1.langStringSetter, LangString("Dies ist eine Test-Zeichenkette@de", "Qu'est-ce que c'est?@fr"))
        self.assertEqual(obj1.integerSetter, {Xsd_int(20), Xsd_int(42)})
        self.assertEqual(obj1.booleanSetter, Xsd_boolean(False))

        obj1.delete()

    def test_value_modifier_B(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr", "Dies ist eine Test-Zeichenkette@de"),
                            langStringSetter2=LangString("C'est un teste2@fr", "Dies ist eine Test-Zeichenkette2@de"),
                            decimalSetter=Xsd_decimal(3.14),
                            integerSetter={-10, 20},
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1[Xsd_QName('test:langStringSetter')][Language.FR] = "Qu'est-ce que c'est?"
        obj1[Xsd_QName('test:integerSetter')].add(42)
        obj1[Xsd_QName('test:integerSetter')].discard(-10)
        obj1[Xsd_QName('test:booleanSetter')] = False
        with self.assertRaises(OldapErrorValue):
            obj1[Xsd_QName('test:stringSetter')].pop()
        with self.assertRaises(OldapErrorValue):
            del obj1[Xsd_QName('test:stringSetter')]
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.stringSetter, {"This is a test string"})
        self.assertEqual(obj1.langStringSetter, LangString("Dies ist eine Test-Zeichenkette@de", "Qu'est-ce que c'est?@fr"))
        self.assertEqual(obj1.integerSetter, {Xsd_int(20), Xsd_int(42)})
        self.assertEqual(obj1.booleanSetter, Xsd_boolean(False))

        obj1.delete()

    def test_value_modifier_C(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr", "Dies ist eine Test-Zeichenkette@de"),
                            langStringSetter2=LangString("C'est un teste2@fr", "Dies ist eine Test-Zeichenkette2@de"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1[Xsd_QName('test:integerSetter')] = [1]
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.integerSetter, {Xsd_int(1)})

    def test_value_modifier_D(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr"),
                            langStringSetter2=LangString("C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1[Xsd_QName('test:langStringSetter')][Language.FR] = "Qu'est-ce que c'est?"
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.langStringSetter, LangString("Qu'est-ce que c'est?@fr"))


    def test_value_modifier_add_lang(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr"),
                            langStringSetter2=LangString("C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1[Xsd_QName('test:langStringSetter')].add("Dies ist eine Test-Zeichenkette@de")
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.langStringSetter, LangString("C'est un teste@fr", "Dies ist eine Test-Zeichenkette@de"))

    def test_value_modifier_remove_lang_A(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("Waseliwas@de", "C'est un teste@fr"),
                            langStringSetter2=LangString("Waseliwas2@de", "C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        del obj1[Xsd_QName('test:langStringSetter')]['de']
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.langStringSetter, LangString("C'est un teste@fr"))

    def test_value_modifier_remove_lang_B(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("Waseliwas@de", "C'est un teste@fr"),
                            langStringSetter2=LangString("Waseliwas2@de", "C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1[Xsd_QName('test:langStringSetter')].remove(Language.DE)
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.langStringSetter, LangString("C'est un teste@fr"))

    def test_value_modifier_remove_lang_D(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("Waseliwas@de", "C'est un teste@fr"),
                            langStringSetter2=LangString("Waseliwas2@de", "C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj1[Xsd_QName('test:langStringSetter')].discard(Language.EN)
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.langStringSetter, LangString("Waseliwas@de", "C'est un teste@fr"))

        with self.assertRaises(OldapErrorKey):
            obj1[Xsd_QName('test:langStringSetter')].remove(Language.EN)

    def test_value_modifier_replace(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr"),
                            langStringSetter2=LangString("C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1[Xsd_QName('test:langStringSetter')] = LangString("FRANCAIS@fr", "DEUTSCH@de")
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertEqual(obj1.langStringSetter, LangString("FRANCAIS@fr", "DEUTSCH@de"))


    def test_value_modifier_delete_A(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr"),
                            langStringSetter2=LangString("C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            integerSetter={20200, 30300},
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        obj1[Xsd_QName('test:integerSetter')] = None
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertIsNone(obj1.integerSetter)

    def test_value_modifier_delete_B(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr"),
                            langStringSetter2=LangString("C'est un teste2@fr"),
                            decimalSetter=Xsd_decimal(3.14),
                            booleanSetter=True,
                            integerSetter={20200, 30300},
                            grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        obj1.create()
        del obj1[Xsd_QName('test:integerSetter')]
        obj1.update()
        obj1 = SetterTester.read(con=self._connection, iri=obj1.iri)
        self.assertIsNone(obj1.integerSetter)

    def test_value_maxcount_mincount(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Person = factory.createObjectInstance('Person')
        p = Person(familyName="Müller",
                   givenName="Max",
                   grantsPermission={Iri('oldap:GenericView'), Iri('oldap:GenericUpdate')})
        p.create()

        obj1 = Person.read(con=self._connection,
                           iri=p.iri)
        with self.assertRaises(OldapErrorValue):
            obj1.familyName.add("Meier")
        with self.assertRaises(OldapErrorValue):
            obj1.givenName.discard("Max")
        with self.assertRaises(OldapErrorValue):
            del obj1.familyName

        obj1.delete()

    def test_value_modifier_norights(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj1 = SetterTester(stringSetter="This is a test string",
                            langStringSetter=LangString("C'est un teste@fr", "Dies ist eine Test-Zeichenkette@de"),
                            langStringSetter2=LangString("C'est un teste2@fr", "Dies ist eine Test-Zeichenkette2@de"),
                            decimalSetter={Xsd_decimal(3.14159), Xsd_decimal(2.71828), Xsd_decimal(1.61803)},
                            integerSetter={-10, 20},
                            booleanSetter=True,
                            attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW,
                                            self._tps.iri.as_qname: DataPermission.DATA_VIEW})
        obj1.create()

        unpriv = Connection(userId="factorytestuser",
                            credentials="Waseliwas",
                            context_name="DEFAULT")
        factory = ResourceInstanceFactory(con=unpriv, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj = SetterTester.read(con=unpriv, iri=obj1.iri)
        self.assertEqual(obj.stringSetter, {"This is a test string"})
        self.assertEqual(obj.langStringSetter, LangString("C'est un teste@fr", "Dies ist eine Test-Zeichenkette@de"))
        self.assertTrue(obj.booleanSetter)
        self.assertEqual(obj.decimalSetter, {Xsd_decimal(3.14159), Xsd_decimal(2.71828), Xsd_decimal(1.61803)})
        self.assertEqual(obj.integerSetter, {-10, 20})

        unpriv2 = Connection(userId="factorytestuser2",
                            credentials="Waseliwas2",
                            context_name="DEFAULT")
        factory = ResourceInstanceFactory(con=unpriv2, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj = SetterTester.read(con=unpriv2, iri=obj1.iri)
        obj.decimalSetter.discard(Xsd_decimal(3.14159))
        with self.assertRaises(OldapErrorNoPermission):
            obj.update()

        factory = ResourceInstanceFactory(con=self._connection, project='test')
        SetterTester = factory.createObjectInstance('SetterTester')
        obj = SetterTester.read(con=self._connection, iri=obj1.iri)
        obj.delete()

    def test_role_map_replacement_preserves_original_permission_snapshot(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Book = factory.createObjectInstance('Book')
        role = Xsd_QName('oldap:Unknown')
        book = Book(title='Role replacement regression', author=Iri('test:DouglasAdams'),
                    pubDate='1995-09-27', attachedToRole={role: DataPermission.DATA_VIEW})
        book.create()
        current = factory.read(book.iri)
        current[Xsd_QName('oldap:attachedToRole')] = {role: DataPermission.DATA_DELETE}
        current[Xsd_QName('oldap:attachedToRole')] = {role: DataPermission.DATA_UPDATE}
        self.assertEqual(current.changeset[Xsd_QName('oldap:attachedToRole')].old_value,
                         {role: DataPermission.DATA_VIEW})
        current.update()
        loaded = factory.read(book.iri)
        self.assertEqual(dict(loaded.attachedToRoleAnnotation), {role: DataPermission.DATA_UPDATE})
        loaded.delete()

    def test_delete_resource(self):
        project = Project.read(con=self._connection, projectIri_SName='test')
        factory = ResourceInstanceFactory(con=self._connection, project=project)
        Book = factory.createObjectInstance('Book')
        b = Book(title="Hitchhiker's Guide to the Galaxy",
                 author=Iri('test:DouglasAdams', validate=False),
                 pubDate="1995-09-27",
                 attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        b.create()
        b = Book.read(con=self._connection,
                       iri=b.iri)
        Page = factory.createObjectInstance('Page')
        p1 = Page(pageDesignation="Cover",
                  pageNum=1,
                  pageDescription=LangString("Cover page of book@en", "Vorderseite des Bucheinschlags@de"),
                  pageInBook=b.iri,
                  attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        p1.create()

        with self.assertRaises(OldapErrorInUse):
            b.delete()

        p1.delete()
        with self.assertRaises(OldapErrorNotFound):
            Page.read(con=self._connection,
                    iri=p1.iri)
        b.delete()
        with self.assertRaises(OldapErrorNotFound):
            b = Book.read(con=self._connection,
                          iri=b.iri)

    def test_change_permissions_A(self):
        project = Project.read(con=self._connection, projectIri_SName='test')

        ps = Role(con=self._connection,
                  roleId="testChangePermission",
                  label=LangString("testChangePermission@en"),
                  comment=LangString("Testing PermissionSet@en"),
                  definedByProject="test")
        ps.create()

        factory = ResourceInstanceFactory(con=self._connection, project=project)
        Book = factory.createObjectInstance('Book')

        b = Book(title="Hitchhiker's Guide to the Galaxy",
                 author=Iri('test:DouglasAdams', validate=False),
                 pubDate="1995-09-27",
                 attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        b.create()
        b = Book.read(con=self._connection,
                      iri=b.iri)
        b.attachedToRole[Xsd_QName('hyha:HyperHamletMember')] = DataPermission.DATA_UPDATE
        b.update()

        b = Book.read(con=self._connection,iri=b.iri)
        self.assertEqual(dict(b.attachedToRole), {Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW,
                                            Xsd_QName('hyha:HyperHamletMember'): DataPermission.DATA_UPDATE})

        unpriv = Connection(userId="factorytestuser",
                            credentials="Waseliwas",
                            context_name="DEFAULT")
        factory = ResourceInstanceFactory(con=unpriv, project=project)
        Book = factory.createObjectInstance('Book')
        b = Book.read(con=self._connection,
                      iri=b.iri)
        b.attachedToRole['oldap:Unknown'] = DataPermission.DATA_UPDATE
        with self.assertRaises(OldapErrorNoPermission):
            b.update()

        with self.assertRaises(OldapErrorNoPermission):
            b.delete()

        factory = ResourceInstanceFactory(con=self._connection, project=project)
        Book = factory.createObjectInstance('Book')
        b = Book.read(con=self._connection,
                      iri=b.iri)
        b.delete()

    def test_search_resource_A(self):
        res = ResourceInstance.search_fulltext(con=self._connection,
                                               project='test',
                                               searchstr='geschichte',
                                               sortBy=[SortBy(Xsd_QName('oldap:creationDate'), SortDir.desc)])

        self.assertIsInstance(res, list)
        if isinstance(res, list):
            self.assertEqual(len(res), 2)
            for x in res:
                self.assertEqual(x["resclass"], Xsd_QName('test:Book'))

        res = ResourceInstance.search_fulltext(con=self._connection,
                                               project='test',
                                               searchstr='spez',
                                               sortBy=[SortBy(Xsd_QName('oldap:creationDate'), SortDir.desc)])
        self.assertIsInstance(res, list)
        if isinstance(res, list):
            self.assertEqual(len(res), 6)
            if isinstance(res, list):
                for x in res:
                    self.assertTrue(x['resclass'] in {Xsd_QName('test:Book'), Xsd_QName('test:Page')})

    def test_search_resource_B(self):
        res = ResourceInstance.all_resources(con=self._connection,
                                             project='test',
                                             resClass='test:Sort',
                                             includeProperties=[Xsd_QName('test:aString'), Xsd_QName('test:aLangstring')],
                                             sortBy = [SortBy(Xsd_QName('oldap:creationDate'), SortDir.asc)])
        self.assertEqual(len(res), 3)
        self.assertEqual(res[0]['iri'][0], Xsd_QName('test:Item1'))
        self.assertEqual(res[1]['iri'][0], Xsd_QName('test:Item2'))
        self.assertEqual(res[2]['iri'][0], Xsd_QName('test:Item3'))

        for r in res:
            self.assertIsNotNone(r[Xsd_QName('oldap:creationDate')])
            self.assertIsNotNone(r[Xsd_QName('test:aString')])
            self.assertIsNotNone(r[Xsd_QName('test:aLangstring')])

    def test_search_resource_C(self):
        res = ResourceInstance.all_resources(con=self._connection,
                                             project='test',
                                             resClass='test:Sort',
                                             includeProperties=[Xsd_QName('test:aString'), Xsd_QName('test:aLangstring')],
                                             sortBy = [SortBy(Xsd_QName('test:aString'), SortDir.asc)])
        self.assertEqual(len(res), 3)
        self.assertEqual(res[0]['iri'][0], Xsd_QName('test:Item1'))
        self.assertEqual(res[1]['iri'][0], Xsd_QName('test:Item2'))
        self.assertEqual(res[2]['iri'][0], Xsd_QName('test:Item3'))

    def test_search_resource_D(self):
        res = ResourceInstance.all_resources(con=self._connection,
                                             project='test',
                                             resClass='test:Sort',
                                             includeProperties=[Xsd_QName('test:aString'), Xsd_QName('test:aLangstring')],
                                             sortBy = [SortBy(Xsd_QName('test:aLangstring'), SortDir.asc)])
        self.assertEqual(len(res), 3)
        self.assertEqual(res[0]['iri'][0], Xsd_QName('test:Item2'))
        self.assertEqual(res[1]['iri'][0], Xsd_QName('test:Item3'))
        self.assertEqual(res[2]['iri'][0], Xsd_QName('test:Item1'))

    def test_search_resource_E(self):
        res = ResourceInstance.all_resources(con=self._connection,
                                             project='test',
                                             resClass='test:Sort',
                                             sortBy = [SortBy(Xsd_QName('test:anInteger'), SortDir.desc)])
        self.assertEqual(len(res), 3)
        self.assertEqual(res[0]['iri'][0], Xsd_QName('test:Item2'))
        self.assertEqual(res[0][Xsd_QName('test:anInteger')], [Xsd_integer(300)])
        self.assertEqual(res[1]['iri'][0], Xsd_QName('test:Item3'))
        self.assertEqual(res[1][Xsd_QName('test:anInteger')], [Xsd_integer(200)])
        self.assertEqual(res[2]['iri'][0], Xsd_QName('test:Item1'))
        self.assertEqual(res[2][Xsd_QName('test:anInteger')], [Xsd_integer(100)])

    #@unittest.skip('Work in progress')
    def test_read_media_object_by_id_A(self):
        res = ResourceInstance.get_media_object_by_id(con=self._connection, mediaObjectId='x_34db.tif')
        self.assertEqual(res['iri'], Iri("urn:uuid:1b8e3f42-6d7a-4c9b-a3f8-93c2e5d7b901"))
        self.assertEqual(res['permval'], Xsd_integer(2))
        self.assertEqual(res['shared:assetId'], Xsd_string('x_34db.tif'))
        self.assertEqual(res['shared:mediaAccessMode'], Xsd_string('local'))
        self.assertEqual(res['shared:originalName'], Xsd_string("testfile.tif"))
        self.assertEqual(res['shared:originalMimeType'], Xsd_string("image/tiff"))
        self.assertEqual(res['shared:serverUrl'], Xsd_string("https://iiif.oldap.org"))
        self.assertEqual(res['shared:protocol'], Xsd_string("iiif"))
        self.assertEqual(res['graph'], Xsd_QName("test:data"))
        self.assertEqual(res['shared:path'], Xsd_string("test/subtest"))
        tinfo = self._connection.token_codec.decode_media_token(res['token'])
        self.assertEqual(tinfo['id'], 'x_34db.tif')
        self.assertEqual(tinfo['path'], 'test/subtest')
        self.assertEqual(tinfo['permval'], 2)
        self.assertEqual(tinfo['assetId'], 'x_34db.tif')

    def test_read_media_object_by_id_B(self):
        res = ResourceInstance.get_media_object_by_id(con=self._connection, mediaObjectId='x_42db.jpg')
        self.assertEqual(res['iri'], Iri("urn:uuid:1b8e3f42-6d7a-4c9b-a3f8-93c2e5d7b999"))
        self.assertEqual(res['permval'], Xsd_integer(2))
        self.assertEqual(res['shared:assetId'], Xsd_string('x_42db.jpg'))
        self.assertEqual(res['shared:mediaAccessMode'], Xsd_string('local'))
        self.assertEqual(res['shared:originalName'], Xsd_string("testfile.jpg"))
        self.assertEqual(res['shared:originalMimeType'], Xsd_string("image/jpeg"))
        self.assertEqual(res['shared:serverUrl'], Xsd_string("https://iiif.oldap.org"))
        self.assertEqual(res['shared:protocol'], Xsd_string("iiif"))
        self.assertEqual(res['graph'], Xsd_QName("test:data"))
        self.assertEqual(res['test:caption'], [Xsd_string("This is a non-real, non-existing image")])
        self.assertEqual(res['shared:path'], Xsd_string("test/subtest"))
        tinfo = self._connection.token_codec.decode_media_token(res['token'])
        self.assertEqual(tinfo['id'], 'x_42db.jpg')
        self.assertEqual(tinfo['path'], 'test/subtest')
        self.assertEqual(tinfo['permval'], 2)
        self.assertEqual(tinfo['assetId'], 'x_42db.jpg')

    def test_read_media_object_by_id_C(self):
        with self.assertRaises(OldapErrorNotFound):
            res = ResourceInstance.get_media_object_by_id(con=self._unpriv, mediaObjectId='Hlon4w5TSplO.tif')

    def test_read_media_object_by_iri_A(self):
        res = ResourceInstance.get_media_object_by_iri(con=self._connection, mediaObjectIri='urn:uuid:1b8e3f42-6d7a-4c9b-a3f8-93c2e5d7b901')
        self.assertEqual(res['iri'], Iri("urn:uuid:1b8e3f42-6d7a-4c9b-a3f8-93c2e5d7b901"))
        self.assertEqual(res['permval'], Xsd_integer(2))
        self.assertEqual(res['shared:assetId'], Xsd_string('x_34db.tif'))
        self.assertEqual(res['shared:mediaAccessMode'], Xsd_string('local'))
        self.assertEqual(res['shared:originalName'], Xsd_string("testfile.tif"))
        self.assertEqual(res['shared:originalMimeType'], Xsd_string("image/tiff"))
        self.assertEqual(res['shared:serverUrl'], Xsd_string("https://iiif.oldap.org"))
        self.assertEqual(res['shared:protocol'], Xsd_string("iiif"))
        self.assertEqual(res['graph'], Xsd_QName("test:data"))
        self.assertEqual(res['shared:path'], Xsd_string("test/subtest"))
        tinfo = self._connection.token_codec.decode_media_token(res['token'])
        self.assertEqual(tinfo['id'], 'x_34db.tif')
        self.assertEqual(tinfo['path'], 'test/subtest')
        self.assertEqual(tinfo['permval'], 2)
        self.assertEqual(tinfo['assetId'], 'x_34db.tif')

    def test_read_media_object_by_iri_B(self):
        res = ResourceInstance.get_media_object_by_iri(con=self._connection, mediaObjectIri='urn:uuid:1b8e3f42-6d7a-4c9b-a3f8-93c2e5d7b999')
        self.assertEqual(res['iri'], Iri("urn:uuid:1b8e3f42-6d7a-4c9b-a3f8-93c2e5d7b999"))
        self.assertEqual(res['permval'], Xsd_integer(2))
        self.assertEqual(res['shared:assetId'], Xsd_string('x_42db.jpg'))
        self.assertEqual(res['shared:mediaAccessMode'], Xsd_string('local'))
        self.assertEqual(res['shared:originalName'], Xsd_string("testfile.jpg"))
        self.assertEqual(res['shared:originalMimeType'], Xsd_string("image/jpeg"))
        self.assertEqual(res['shared:serverUrl'], Xsd_string("https://iiif.oldap.org"))
        self.assertEqual(res['shared:protocol'], Xsd_string("iiif"))
        self.assertEqual(res['graph'], Xsd_QName("test:data"))
        self.assertEqual(res['test:caption'], [Xsd_string("This is a non-real, non-existing image")])
        self.assertEqual(res['shared:path'], Xsd_string("test/subtest"))
        tinfo = self._connection.token_codec.decode_media_token(res['token'])
        self.assertEqual(tinfo['id'], 'x_42db.jpg')
        self.assertEqual(tinfo['path'], 'test/subtest')
        self.assertEqual(tinfo['permval'], 2)
        self.assertEqual(tinfo['assetId'], 'x_42db.jpg')


    def test_create_media_object(self):
        dm = DataModel.read(con=self._connection, project='test')
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        MLE = factory.createObjectInstance('test:MediaLibraryEntry')
        mle = MLE(originalName='MyCarnivalImagetif',
                  type='dcmitype:StillImage',
                  mediaAccessMode='local',
                  originalMimeType='image/tiff',
                  assetId='x_34dbY4.tif',
                  serverUrl='http://iiif.oldap.org/iiif/3/',
                  path='test/subtest',
                  protocol='iiif',
                  derivativeName='iiif.tif',
                  caption='My Carnival Image of 1968 with the Bohrerhof-Clique',
                  grantsPermission=Iri('oldap:GenericView'))
        mle.create()
        data = ResourceInstance.read_data(con=self._connection, iri=mle.iri, projectShortName='test')
        self.assertEqual(data['shared:originalName'], ["MyCarnivalImagetif"])
        self.assertEqual(data['shared:mediaAccessMode'], ['local'])
        self.assertEqual(data['shared:originalMimeType'], ['image/tiff'])
        self.assertEqual(data['shared:serverUrl'], ['http://iiif.oldap.org/iiif/3/'])
        self.assertEqual(data['shared:assetId'], ['x_34dbY4.tif'])
        self.assertEqual(data['shared:protocol'], ['iiif'])
        self.assertEqual(data['shared:derivativeName'], ['iiif.tif'])
        self.assertEqual(data['shared:path'], ['test/subtest'])
        self.assertEqual(data['test:caption'], ['My Carnival Image of 1968 with the Bohrerhof-Clique'])


        data2 = ResourceInstance.get_media_object_by_id(con=self._connection, mediaObjectId='x_34dbY4.tif')
        self.assertEqual(data2['shared:mediaAccessMode'], 'local')
        self.assertEqual(data2['shared:originalName'], "MyCarnivalImagetif")
        self.assertEqual(data2['shared:originalMimeType'], 'image/tiff')
        self.assertEqual(data2['shared:serverUrl'], 'http://iiif.oldap.org/iiif/3/')
        self.assertEqual(data2['shared:protocol'], 'iiif')
        self.assertEqual(data2['shared:path'], 'test/subtest')
        mle.delete()

    def test_create_external_http_media_object(self):
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        MediaObject = factory.createObjectInstance('shared:MediaObject')
        media = MediaObject(type='dcmitype:StillImage',
                            mediaAccessMode='external',
                            protocol='http',
                            mediaUrl='https://example.org/media/full.jpg',
                            thumbnailUrl='https://example.org/media/thumb.jpg',
                            attachedToRole={Xsd_QName('oldap:Unknown'): DataPermission.DATA_VIEW})
        media.create()

        data = ResourceInstance.get_media_object_by_iri(con=self._connection, mediaObjectIri=media.iri)
        self.assertEqual(data['shared:mediaAccessMode'], 'external')
        self.assertEqual(data['shared:protocol'], 'http')
        self.assertEqual(data['shared:mediaUrl'], 'https://example.org/media/full.jpg')
        self.assertEqual(data['shared:thumbnailUrl'], 'https://example.org/media/thumb.jpg')
        self.assertNotIn('shared:assetId', data)
        self.assertNotIn('shared:path', data)
        media.delete()

    def test_create_location(self):
        dm = DataModel.read(con=self._connection, project='test')
        factory = ResourceInstanceFactory(con=self._connection, project='test')
        Location = factory.createObjectInstance('test:Location')
        loc = Location(loc=Geo_wktLiteral("POLYGON((7.540 47.545, 7.560 47.545, 7.560 47.555, 7.540 47.555, 7.540 47.545))"))
        loc.create()
        iri = loc.iri
        loc2 = Location.read(con=self._connection, iri=iri)
        self.assertEqual(loc2.loc, {Geo_wktLiteral("POLYGON((7.540 47.545, 7.560 47.545, 7.560 47.555, 7.540 47.555, 7.540 47.545))")})
        loc.delete()

if __name__ == '__main__':
    unittest.main()
