"""Candidate search acceptance on an owned, socket-free disposable Jena fixture.

The imported fixture verifies the pinned Fuseki JAR and starts its own Java/TDB
process. It never connects to a configured service; no local/Home/Production
repository is used. Run with OLDAP_TEST_FUSEKI_JAR and OLDAP_TEST_JAVA_HOME.
"""
from unittest.mock import patch

from flask import Flask

from oldaplib.test.test_assertion_annotation import native
from oldaplib.src.helpers.context import Context
from oldaplib.src.objectfactory import ResourceInstance, SortBy
from oldaplib.src.resource_transaction import resource_transaction
from oldaplib.src.xsd.iri import Iri
from oldaplib.src.xsd.xsd_qname import Xsd_QName


def seed_candidates(env):
    """Create multivalued readable records and deliberately unreadable controls."""
    for name, labels in [('One', ['Alpha', 'Alternative']), ('Two', ['Beta']),
                         ('Three', ['Gamma']), ('Hidden', ['A hidden record'])]:
        env.Trip(iri=Iri('travel:' + name), label=labels).create()
    context = Context(name=env.con.context_name).sparql_context
    with resource_transaction(env.con):
        # Retain the grant annotation but remove asserted membership. A caller's
        # candidate list must not make that orphan permission annotation usable.
        env.con.transaction_update(context + '''DELETE WHERE {
          GRAPH travel:data { travel:Hidden oldap:attachedToRole ?role }
        }; INSERT DATA {
          GRAPH travel:data {
            travel:OtherRole a travel:Trip ; travel:label "Not our role" ; oldap:attachedToRole travel:Outsider .
            <urn:outsider-grant> rdf:reifies <<( travel:OtherRole oldap:attachedToRole travel:Outsider )>> ;
                oldap:hasDataPermission oldap:DATA_UPDATE .
          }
          GRAPH <https://annotation.test/foreign> {
            travel:Foreign a travel:Trip ; travel:label "Foreign" ; oldap:attachedToRole travel:Reader .
            <urn:foreign-grant> rdf:reifies <<( travel:Foreign oldap:attachedToRole travel:Reader )>> ;
                oldap:hasDataPermission oldap:DATA_UPDATE .
          }
        }''')
    return ['travel:Three', 'travel:Hidden', 'travel:One', 'travel:Two', 'travel:One',
            'travel:Missing', 'travel:Foreign', 'travel:A', 'travel:OtherRole']


def ids(rows):
    """Normalize returned qualified identifiers for readable assertions."""
    return [str(row['iri']) for row in rows]


def test_candidate_acl_counts_distinct_pages_and_current_revocation(native):
    candidates = seed_candidates(native)
    options = dict(resClass='travel:Trip', resourceIris=candidates,
                   includeProperties={Xsd_QName('travel:label')},
                   sortBy=[SortBy(Xsd_QName('travel:label'))])
    read = lambda **overrides: ResourceInstance.search(native.con, native.project, **{**options, **overrides})
    all_rows = read(limit=100)
    assert ids(all_rows) == ['travel:One', 'travel:Two', 'travel:Three']
    assert sorted(str(value) for value in all_rows[0]['travel:label']) == ['Alpha', 'Alternative']
    assert int(read(countOnly=True, limit=1, offset=99)) == 3
    assert ids(read(limit=2)) == ['travel:One', 'travel:Two']
    assert ids(read(limit=2, offset=2)) == ['travel:Three']
    assert read(limit=2, offset=4) == []
    assert read(resourceIris=[]) == []
    assert int(read(resourceIris=[], countOnly=True)) == 0
    assert read(resourceIris=['travel:Hidden', 'travel:Missing', 'travel:Foreign']) == []
    assert int(read(resourceIris=['travel:Hidden', 'travel:Missing', 'travel:Foreign'], countOnly=True)) == 0
    # The same candidate set is reauthorized after a grant disappears.
    with resource_transaction(native.con):
        native.con.transaction_update(Context(name=native.con.context_name).sparql_context +
            'DELETE WHERE { GRAPH travel:data { travel:Two oldap:attachedToRole ?role } }')
    assert ids(read(limit=100)) == ['travel:One', 'travel:Three']
    assert int(read(countOnly=True)) == 2
    # Unrestricted search retains the same current authorization contract.
    assert ids(read(resourceIris=None, limit=100)) == ['travel:One', 'travel:Three']
    # Revoking the reader's role membership also applies to a previously cached
    # candidate set; no actor membership is inferred from the candidate list.
    with resource_transaction(native.con):
        native.con.transaction_update(Context(name=native.con.context_name).sparql_context +
            f'DELETE DATA {{ GRAPH oldap:admin {{ {native.con.userIri.toRdf} oldap:hasRole travel:Reader }} }}')
    assert read(limit=100) == []
    assert int(read(countOnly=True)) == 0


def test_api_candidate_search_keeps_actual_jena_permissions_and_paging(native):
    from oldap_api.views.instance_views import instance_bp
    candidates = seed_candidates(native)
    app = Flask(__name__)
    app.register_blueprint(instance_bp)
    body = {'resourceIris': candidates, 'includeProperties': ['travel:label'],
            'sortBy': ['travel:label|asc'], 'limit': 2, 'offset': 1}
    with patch('oldap_api.authentication.Connection', return_value=native.con):
        client = app.test_client()
        headers = {'Authorization': 'Bearer native-test'}
        path = '/data/search/travel/class/travel:Trip'
        response = client.post(path, json=body, headers=headers)
        assert response.status_code == 200, response.json
        assert ids(response.json) == ['travel:Two', 'travel:Three']
        count = client.post(path, json={**body, 'countOnly': True}, headers=headers)
        assert count.status_code == 200 and count.json == {'count': 3}
        empty = client.post(path, json={**body, 'resourceIris': []}, headers=headers)
        assert empty.status_code == 200 and empty.json == []
        hidden = client.post(path, json={**body, 'resourceIris': ['travel:Hidden'], 'countOnly': True}, headers=headers)
        assert hidden.status_code == 200 and hidden.json == {'count': 0}
        # The classless route can use candidates alone, with no broadened scope.
        one = client.post('/data/search/travel', json={'resourceIris': ['travel:One', 'travel:Hidden']}, headers=headers)
        assert one.status_code == 200 and ids(one.json) == ['travel:One']
