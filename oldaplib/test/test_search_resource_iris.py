"""Candidate-restricted searches preserve permissions and resource-level paging."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from oldaplib.src.dtypes.namespaceiri import NamespaceIRI
from oldaplib.src.helpers.context import Context
from oldaplib.src.helpers.oldaperror import OldapErrorValue
from oldaplib.src.objectfactory import CompOp, ResourceInstance, SearchFilter, SortBy, normalize_search_resource_iris
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_qname import Xsd_QName


@pytest.mark.parametrize('rdf12', [False, True])
@pytest.mark.parametrize('count', [False, True])
@pytest.mark.parametrize('candidates', [[], ['demo:first', 'https://example.org/second', 'demo:first']])
@pytest.mark.parametrize('source_filter', [False, True])
def test_candidates_intersect_acl_before_count_and_page(rdf12, count, candidates, source_filter):
    context = Context(name='SEARCH_CANDIDATES_UNIT')
    context['demo'] = NamespaceIRI('https://example.org/demo/')
    reply = {'head': {'vars': ['numResult']}, 'results': {'bindings': [
        {'numResult': {'type': 'literal', 'datatype': 'http://www.w3.org/2001/XMLSchema#integer', 'value': '0'}}
    ]}} if count else {'head': {'vars': []}, 'results': {'bindings': []}}
    con = SimpleNamespace(context_name='SEARCH_CANDIDATES_UNIT', userIri=Iri('https://example.org/reader'),
                          _resource_search_rdf12=rdf12, in_transaction=lambda: False,
                          query=Mock(return_value=reply))
    with patch('oldaplib.src.objectfactory.Project.read', return_value=SimpleNamespace(projectShortName='demo')):
        result = ResourceInstance.search(con, 'demo', resClass='demo:Record', resourceIris=candidates,
                                        filter=[SearchFilter(Xsd_QName('demo:source'), CompOp.EQ, Iri('demo:Kimnet'))]
                                        if source_filter else None,
                                        countOnly=count, limit=2, offset=3,
                                        includeProperties={Xsd_QName('demo:title')},
                                        sortBy=[SortBy(Xsd_QName('demo:title'))])
    assert int(result) == 0 if count else result == []
    query = con.query.call_args.args[0]
    expected = 'VALUES ?res { demo:first <https://example.org/second> }' if candidates else 'VALUES ?res {  }'
    assert expected in query
    assert query.count(expected) == 1
    assert query.index(expected) < query.index('oldap:hasRole ?role')
    assert '?res oldap:attachedToRole ?role' in query
    assert 'oldap:hasDataPermission ?DataPermission' in query
    assert 'FILTER(?permval >=' in query
    if source_filter:
        assert 'demo:source' in query and 'demo:Kimnet' in query
    if rdf12:
        assert 'rdf:reifies <<(' in query
    else:
        assert '<< ?res oldap:attachedToRole ?role >> oldap:hasDataPermission' in query
    if count:
        assert 'COUNT(DISTINCT ?res)' in query
        assert 'LIMIT' not in query and '?sort_0_raw' not in query
    else:
        assert query.index(expected) < query.index('LIMIT 2 OFFSET 3') < query.index('OPTIONAL { ?res demo:title ?title }')
        assert 'ASC(STR(?res))' in query


@pytest.mark.parametrize('value', [None, 'demo:first', {}, [None], [True], [''], ['not an iri'],
                                  ['https://example.org/> } UNION { ?s ?p ?o'], ['urn:uuid:x>'],
                                  [Iri('urn:uuid:x>')], ['urn:uuid:x\\u003e'], ['demo:first'] * 10001])
def test_invalid_candidates_fail_without_backend_access(value):
    with pytest.raises(OldapErrorValue):
        normalize_search_resource_iris(value)


def test_validation_retains_empty_set_and_deduplicates_without_generating_identifiers():
    assert normalize_search_resource_iris([]) == []
    assert [str(iri) for iri in normalize_search_resource_iris(['demo:first', Iri('demo:first')])] == ['demo:first']


def test_candidate_only_search_is_valid_and_absent_restriction_keeps_broad_plan():
    reply = {'head': {'vars': []}, 'results': {'bindings': []}}
    con = SimpleNamespace(context_name='SEARCH_CANDIDATES_UNIT', userIri=Iri('https://example.org/reader'),
                          _resource_search_rdf12=True, in_transaction=lambda: False,
                          query=Mock(return_value=reply))
    with patch('oldaplib.src.objectfactory.Project.read', return_value=SimpleNamespace(projectShortName='demo')):
        assert ResourceInstance.search(con, 'demo', resourceIris=['demo:first']) == []
        restricted = con.query.call_args.args[0]
        assert ResourceInstance.search(con, 'demo', resClass='demo:Record') == []
        broad = con.query.call_args.args[0]
        assert ResourceInstance.search(con, 'demo', resClass='demo:Record',
                                       filter=[SearchFilter(Xsd_QName('demo:source'), CompOp.EQ,
                                                            Iri('demo:Kimnet'))]) == []
        relationship_only = con.query.call_args.args[0]
    assert 'VALUES ?res { demo:first }' in restricted
    assert 'oldap:hasDataPermission' in restricted
    assert 'VALUES ?res' not in broad
    assert 'BIND(SUBJECT(?accessTriple) AS ?res)' in broad
    assert 'rdf:reifies <<(' in relationship_only
    assert 'BIND(SUBJECT(?accessTriple) AS ?res)' not in relationship_only
    assert '{ SELECT DISTINCT ?res WHERE' in relationship_only
