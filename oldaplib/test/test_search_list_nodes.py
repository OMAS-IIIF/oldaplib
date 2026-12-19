"""Exercise real search decoding with isolated SPARQL responses and cold contexts."""

from unittest.mock import Mock
from uuid import uuid4

import pytest

from oldaplib.src.dtypes.namespaceiri import NamespaceIRI
from oldaplib.src.helpers.context import Context
from oldaplib.src.iconnection import IConnection
from oldaplib.src.objectfactory import ResourceInstance
from oldaplib.src.project import Project
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_ncname import Xsd_NCName
from oldaplib.src.xsd.xsd_qname import Xsd_QName


def result(**uris):
    """Build one SELECT row without a running database."""
    return {'head': {'vars': list(uris)}, 'results': {'bindings': [
        {name: {'type': 'uri', 'value': value} for name, value in uris.items()}
    ]}}


@pytest.fixture(params=['/', '#'])
def search_project(request):
    """Use a new context per test for both supported namespace delimiters."""
    suffix = request.param
    con = Mock(spec=IConnection)
    con.context_name = 'SEARCH_' + uuid4().hex
    con.userIri = Iri('urn:reader')
    con.in_transaction.return_value = False
    con._list_node_context_projects = set()
    project = Mock(spec=Project)
    project.projectShortName = Xsd_NCName('demo')
    base = 'https://example.org/demo'
    project.namespaceIri = NamespaceIRI(base + suffix)
    Context(name=con.context_name)['demo'] = project.namespaceIri
    return con, project


@pytest.mark.parametrize('exact_class', [False, True])
@pytest.mark.parametrize('transaction', [False, True])
def test_projected_list_node_on_first_and_later_pages(exact_class, transaction, search_project):
    """Discovery must follow the active reader and run once across both pages."""
    con, project = search_project
    con.in_transaction.return_value = transaction
    namespace = str(project.namespaceIri)
    node = namespace[:-1] + '/Roles#Independent'
    prop = Xsd_QName('demo:role')
    page = (result(s='urn:item', o0=node) if exact_class else
            result(res='urn:item', resclass=namespace + 'Record', role=node))
    reader = con.transaction_query if transaction else con.query
    reader.side_effect = [page, result(list=namespace + 'Roles'), page]
    search = ResourceInstance.all_resources if exact_class else ResourceInstance.search
    for offset in [0, 1]:
        rows = search(con, project, resClass='demo:Record', includeProperties=[prop], limit=1, offset=offset)
        value = rows[0][prop if exact_class else str(prop)][0]
        assert str(value) == 'L-Roles:Independent'
    assert reader.call_count == 3
    assert 'FROM demo:lists' in reader.call_args_list[1].args[0]
    (con.query if transaction else con.transaction_query).assert_not_called()


def test_unrelated_iris_need_no_list_query(search_project):
    """External fragments and ordinary project references retain their meaning."""
    con, project = search_project
    namespace = str(project.namespaceIri)
    external = 'https://other.example/demo/Roles#Independent'
    con.query.return_value = result(res='urn:item', resclass=namespace + 'Record',
                                    role=external, owner=namespace + 'Museum')
    rows = ResourceInstance.search(con, project, resClass='demo:Record',
                                   includeProperties={Xsd_QName('demo:role'), Xsd_QName('demo:owner')})
    assert str(rows[0]['demo:role'][0]) == external
    assert str(rows[0]['demo:owner'][0]) == 'demo:Museum'
    con.query.assert_called_once()
