"""Scale/authorization acceptance for synthetic KIMnet candidates on owned Jena.

This uses the socket-free disposable fixture, never a configured database. The
1,200 catalogue records use deterministic UUIDs and KIMnet source identifiers;
labels and roles are synthetic, not copied museum metadata. Set
OLDAP_CANDIDATE_SCALE_RECEIPT for JSON timings. An explicit local
OLDAP_CANDIDATE_SCALE_SOURCE plus OLDAP_CANDIDATE_SCALE_HELPER select saved
baseline modules. OLDAP_CANDIDATE_SCALE_PROBE=N runs only N page/count samples
and marks the receipt as incomplete acceptance.
Every query has a 30-second watchdog which terminates only this fixture's JVM.
"""
import hashlib
import importlib.util
import inspect
import json
import os
from pathlib import Path
import statistics
import sys
from threading import Timer
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5
from unittest.mock import patch
from contextlib import ExitStack

from flask import Flask

from oldaplib.test.test_assertion_annotation import native
from oldaplib.src.enums.datapermissions import DataPermission
from oldaplib.src.helpers.context import Context
from oldaplib.src import objectfactory
from oldaplib.src.resource_transaction import resource_transaction
from oldaplib.src.resourceclass import ResourceClass
from oldaplib.src.propertyclass import PropertyClass
from oldaplib.src.xsd.dating import Dating, DatePrecision
from oldaplib.src.xsd.xsd_qname import Xsd_QName
from oldaplib.src.xsd.iri import Iri


def _identifier(index):
    """Return stable synthetic UUIDs without querying or contacting KIMnet."""
    return str(uuid5(NAMESPACE_URL, f'https://kimnet.test/acceptance/{index}'))


def _seed(env):
    """Bulk-load catalogue rows, redundant grants and adversarial ACL controls."""
    trip = ResourceClass.read(env.con, env.project, 'travel:Trip', ignore_cache=True)
    trip[Xsd_QName('travel:dating')] = PropertyClass(
        con=env.con, project=env.project, property_class_iri='travel:dating', toClass='oldap:Dating')
    trip.update()
    iris = [f'urn:uuid:{_identifier(index)}' for index in range(1200)]
    triples = []

    def record(iri, label, roles=('travel:Reader',), permission='oldap:DATA_UPDATE',
               membership=True, resource_class='travel:Trip', duplicate=False, source='travel:Kimnet'):
        subject = f'<{iri}>'
        rows = [f'{subject} a {resource_class}; travel:label {json.dumps(label)}; travel:externalSource {source} .']
        for role in roles:
            if membership:
                rows.append(f'{subject} oldap:attachedToRole {role} .')
            for copy in range(2 if duplicate else 1):
                grant = f'<urn:scale:grant:{_identifier(iri + role)}:{copy}>'
                rows.append(f'{grant} rdf:reifies <<( {subject} oldap:attachedToRole {role} )>> ; '
                            f'oldap:hasDataPermission {permission} .')
        return rows

    for index, iri in enumerate(iris):
        roles = ('travel:Reader', 'travel:Alternate') if index % 10 == 0 else (
            ('travel:Reader',) if index % 2 == 0 else ('travel:Alternate',))
        triples.extend(record(iri, f'KIMnet {index:04d} Fasnacht', roles,
                              permission='oldap:DATA_VIEW' if index == 1199 else 'oldap:DATA_UPDATE',
                              duplicate=index % 7 == 0))
        dating = Dating((1950,), (1950,), datePrecision=DatePrecision.YEAR,
                        verbatimDate='Fasnacht 1950', iri=Iri(f'urn:scale:dating:{index}'))
        triples.extend(objectfactory._dating_insert_triples_for_item(dating, set()))
        triples.append(f'<{iri}> travel:dating {dating.iri.toRdf} .')
        triples.append(f'<{iri}> travel:sourceIdentity "kimnet:{_identifier(index)}"; '
                       f'travel:catalog <https://www.kimnet.ch/objects/{_identifier(index)}> .')
        # Real archives carry assertion annotations besides permission grants.
        # These deliberately share rdf:reifies so the old partially-bound grant
        # scan must sift a representative metadata volume, not just ACL rows.
        for annotation in range(20):
            triples.append(f'<urn:scale:metadata:{index}:{annotation}> '
                           f'rdf:reifies <<( <{iri}> travel:label "KIMnet {index:04d} Fasnacht" )>>; '
                           f'travel:sourceNote "Synthetic source note {annotation}" .')
        if index % 17 == 0:
            triples.append(f'<{iri}> travel:label "ZZZ alternative title {index:04d}" .')
    controls = {name: f'urn:uuid:{_identifier(name)}' for name in (
        'orphan', 'outsider', 'restricted', 'ungranted', 'foreign', 'wrong-class', 'wrong-source', 'missing', 'outside-candidates')}
    triples.extend(record(controls['orphan'], 'A orphan', membership=False))
    triples.extend(record(controls['outsider'], 'A outsider', roles=('travel:Outsider',)))
    triples.extend(record(controls['restricted'], 'A restricted', permission='oldap:DATA_RESTRICTED'))
    triples.extend(record(controls['ungranted'], 'A ungranted', roles=()))
    triples.append(f"<{controls['ungranted']}> oldap:attachedToRole travel:Reader .")
    triples.extend(record(controls['wrong-class'], 'A wrong class', resource_class='travel:Location'))
    triples.extend(record(controls['outside-candidates'], 'A outside candidates'))
    triples.extend(record(controls['wrong-source'], 'A wrong source', source='travel:OtherSource'))
    foreign = record(controls['foreign'], 'A foreign')
    context = Context(name=env.con.context_name).sparql_context
    with resource_transaction(env.con):
        env.con.transaction_update(context + f'''INSERT DATA {{
          GRAPH oldap:admin {{
            {env.con.userIri.toRdf} oldap:hasRole travel:Alternate .
            oldap:DATA_RESTRICTED oldap:permissionValue {DataPermission.DATA_RESTRICTED.numeric.toRdf} .
            oldap:DATA_VIEW oldap:permissionValue {DataPermission.DATA_VIEW.numeric.toRdf} .
          }}
          GRAPH travel:data {{ {' '.join(triples)} }}
          GRAPH <https://annotation.test/foreign> {{ {' '.join(foreign)} }}
        }}''')
    # Reverse input order and include repeated IRIs: selection must still use
    # resource-level ordering/deduplication, not caller order or grant count.
    candidates = list(reversed(iris)) + [value for name, value in controls.items()
                                       if name != 'outside-candidates'] + iris[:13]
    return iris, controls, candidates


def _search_module():
    """Optionally import an explicit saved baseline, without modifying checkout."""
    path = os.environ.get('OLDAP_CANDIDATE_SCALE_SOURCE')
    if not path:
        return objectfactory
    spec = importlib.util.spec_from_file_location('candidate_scale_baseline', Path(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    helper_path = os.environ.get('OLDAP_CANDIDATE_SCALE_HELPER')
    if not helper_path:
        raise ValueError('An explicit baseline source requires OLDAP_CANDIDATE_SCALE_HELPER too.')
    helper_spec = importlib.util.spec_from_file_location('candidate_scale_baseline_helper', Path(helper_path))
    helper = importlib.util.module_from_spec(helper_spec)
    sys.modules[helper_spec.name] = helper
    helper_spec.loader.exec_module(helper)
    module.class_choices = helper.class_choices
    return module


def test_kimnet_1200_candidates_permissions_and_pages(native, monkeypatch):
    """Check 1,200 readable candidates, denied controls, pages and live revocation.

    Timings are evidence, not a machine-speed assertion. The generous watchdog
    prevents a regressed query from holding an owned JVM indefinitely.
    """
    iris, controls, candidates = _seed(native)
    module = _search_module()
    source = Path(module.__file__)
    report = {'scope': 'Synthetic KIMnet UUID catalogue; owned socket-free Jena/TDB only',
              'readable_candidates': len(iris), 'unique_candidates': len(set(candidates)),
              'background_metadata_reifiers': 24000,
              'projection': ['travel:label', 'travel:sourceIdentity', 'travel:dating'],
              'structured_dating_api': True,
              'source_filter': 'travel:externalSource == travel:Kimnet (IRI)',
              'fixture_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'source_revision': os.environ.get('OLDAP_CANDIDATE_SCALE_SOURCE_REVISION', 'working tree'),
              'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'class_choices_sha256': hashlib.sha256(Path(inspect.getsourcefile(module.class_choices)).read_bytes()).hexdigest(),
              'source': str(source), 'query_timeout_seconds': 30,
              'measurements_ms': {}, 'completed_checks': [], 'passed': False}
    original_query = native.con.query
    timed_out = []

    def bounded_query(query, format=None):
        query_path = os.environ.get('OLDAP_CANDIDATE_SCALE_QUERY')
        if query_path and not Path(query_path).exists():
            Path(query_path).write_text(query)
        def terminate_owned_probe():
            timed_out.append(True)
            native.con.process.kill()
        watchdog = Timer(30, terminate_owned_probe)
        watchdog.daemon = True
        watchdog.start()
        try:
            return original_query(query, format)
        finally:
            watchdog.cancel()

    monkeypatch.setattr(native.con, 'query', bounded_query)
    options = dict(resClass='travel:Trip', resourceIris=candidates,
                   filter=[module.SearchFilter(prop=Xsd_QName('travel:externalSource'),
                                               op=module.CompOp.EQ, value=Iri('travel:Kimnet'))],
                   includeProperties={Xsd_QName('travel:label'), Xsd_QName('travel:sourceIdentity'), Xsd_QName('travel:dating')},
                   sortBy=[module.SortBy(Xsd_QName('travel:label'))])

    def read(name, **overrides):
        started = perf_counter()
        try:
            return module.ResourceInstance.search(native.con, native.project, **{**options, **overrides})
        finally:
            elapsed = (perf_counter() - started) * 1000
            report['measurements_ms'].setdefault(name, []).append(elapsed)
            print(json.dumps({'query': name, 'milliseconds': elapsed}), flush=True)

    def ids(rows):
        return [str(row['iri']) for row in rows]

    def update(body):
        with resource_transaction(native.con):
            native.con.transaction_update(Context(name=native.con.context_name).sparql_context + body)

    try:
        probe_only = bool(os.environ.get('OLDAP_CANDIDATE_SCALE_PROBE'))
        for _ in range(int(os.environ['OLDAP_CANDIDATE_SCALE_PROBE']) if probe_only else 3):
            first = read('first_page', limit=48)
            assert ids(first) == iris[:48]
            assert int(read('count', countOnly=True, limit=1, offset=9999)) == 1200
        if probe_only:
            report['probe_complete'] = True
            report['completed_checks'].append('first page and count only; not full acceptance')
            return
        assert sorted(str(value) for value in first[0]['travel:label']) == [
            'KIMnet 0000 Fasnacht', 'ZZZ alternative title 0000']
        assert str(first[0]['travel:sourceIdentity'][0]) == f'kimnet:{_identifier(0)}'
        assert ids(read('second_page', limit=48, offset=48)) == iris[48:96]
        assert ids(read('last_page', limit=48, offset=1152)) == iris[1152:]
        assert read('after_last_page', limit=48, offset=1200) == []
        assert read('empty_page', resourceIris=[]) == []
        assert int(read('empty_count', resourceIris=[], countOnly=True)) == 0
        assert read('denied_only', resourceIris=[v for k, v in controls.items()
                                               if k != 'outside-candidates']) == []
        # A valid readable record outside the candidate set exists, but must not
        # leak into page/count. Conversely, explicitly selecting it works.
        assert ids(read('explicit_other_candidate', resourceIris=[controls['outside-candidates']])) == [controls['outside-candidates']]
        report['completed_checks'].append('candidate intersection, class/graph exclusion, ACL controls, duplicates, multivalues, stable 48-row pages and counts')
        from oldap_api.views.instance_views import instance_bp
        app = Flask(__name__)
        app.register_blueprint(instance_bp)
        body = {'resourceIris': candidates, 'includeProperties': ['travel:label', 'travel:dating'],
                'filter': [{'property': 'travel:externalSource', 'op': '==',
                            'value': 'travel:Kimnet', 'type': 'iri'}],
                'sortBy': ['travel:label|asc'], 'limit': 48, 'offset': 48}
        with ExitStack() as stack:
            stack.enter_context(patch('oldap_api.authentication.Connection', return_value=native.con))
            for name in ('ResourceInstance', 'SearchFilter', 'CompOp', 'SortBy', 'SortDir', 'SortKind', 'LogicOp'):
                stack.enter_context(patch('oldap_api.views.instance_views.' + name, getattr(module, name)))
            client = app.test_client()
            headers = {'Authorization': 'Bearer synthetic-scale-test',
                       'Accept': 'application/json; dating=structured'}
            path = '/data/search/travel/class/travel:Trip'
            started = perf_counter()
            try:
                page = client.post(path, json=body, headers=headers)
            finally:
                elapsed = (perf_counter() - started) * 1000
                report['measurements_ms']['api_structured_dating_page'] = [elapsed]
                print(json.dumps({'query': 'api_structured_dating_page', 'milliseconds': elapsed}), flush=True)
            assert page.status_code == 200, page.json
            assert ids(page.json) == iris[48:96]
            for row in page.json:
                date = row['travel:dating'][0]
                assert date['dateStart'] == [1950] and date['dateEnd'] == [1950]
                assert date['datePrecision'] == 'YEAR' and date['verbatimDate'] == 'Fasnacht 1950'
            count = client.post(path, json={**body, 'countOnly': True}, headers=headers)
            assert count.status_code == 200 and count.json == {'count': 1200}
        report['completed_checks'].append('actual Flask candidate POST: second 48-row page with structured Dating hydration and count, real disposable Jena permissions')
        # Remove every annotation for a record while retaining asserted role links.
        update(f'''DELETE {{ GRAPH travel:data {{ ?grant ?p ?o }} }} WHERE {{
          GRAPH travel:data {{ ?grant rdf:reifies ?triple; ?p ?o .
            FILTER(isTRIPLE(?triple) && SUBJECT(?triple) = <{iris[0]}> && PREDICATE(?triple) = oldap:attachedToRole) }}
        }}''')
        assert ids(read('grant_revoked_page', limit=48)) == iris[1:49]
        assert int(read('grant_revoked_count', countOnly=True)) == 1199
        update(f'DELETE WHERE {{ GRAPH travel:data {{ <{iris[1]}> oldap:attachedToRole ?role }} }}')
        assert int(read('resource_membership_revoked_count', countOnly=True)) == 1198
        # Lower a real grant below DATA_VIEW, while keeping both asserted links.
        update(f'''DELETE {{ GRAPH travel:data {{ ?grant oldap:hasDataPermission ?permission }} }}
        INSERT {{ GRAPH travel:data {{ ?grant oldap:hasDataPermission oldap:DATA_RESTRICTED }} }} WHERE {{
          GRAPH travel:data {{ ?grant rdf:reifies <<( <{iris[2]}> oldap:attachedToRole travel:Reader )>>;
                                      oldap:hasDataPermission ?permission }} }}''')
        assert int(read('permission_lowered_count', countOnly=True)) == 1197
        assert ids(read('three_revoked_page', limit=48)) == iris[3:51]
        report['completed_checks'].append('grant deletion, asserted resource-role deletion and permission downgrade immediately rechecked')
        update(f'DELETE DATA {{ GRAPH oldap:admin {{ {native.con.userIri.toRdf} oldap:hasRole travel:Reader }} }}')
        remaining = [iri for index, iri in enumerate(iris) if index >= 3 and (index % 2 or index % 10 == 0)]
        assert int(read('reader_role_revoked_count', countOnly=True)) == len(remaining)
        assert ids(read('reader_role_revoked_page', limit=48)) == remaining[:48]
        update(f'DELETE DATA {{ GRAPH oldap:admin {{ {native.con.userIri.toRdf} oldap:hasRole travel:Alternate }} }}')
        assert int(read('all_reader_roles_revoked_count', countOnly=True)) == 0
        assert read('all_reader_roles_revoked_page', limit=48) == []
        report['completed_checks'].append('reader role revocation retains independently authorized role, then denies all after final membership removal')
        report['passed'] = True
    finally:
        report['timed_out'] = bool(timed_out)
        report['median_ms'] = {name: statistics.median(values) for name, values in report['measurements_ms'].items()}
        receipt = os.environ.get('OLDAP_CANDIDATE_SCALE_RECEIPT')
        if receipt:
            Path(receipt).write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report))


def test_class_candidates_preserve_diamond_cycles_and_unmodeled_types(native):
    """Schema-first selection retains asserted class/graph boundaries on real ARQ."""
    module = _search_module()
    statements = []
    rows = {'Direct': 'Trip', 'Inherited': 'Child', 'Cyclic': 'CycleA',
            'Unmodeled': 'ExternalClass', 'Wrong': 'Location', 'Foreign': 'ForeignClass'}
    for name, cls in rows.items():
        statements.append(f"""travel:{name} a travel:{cls}; travel:label "{name}";
            travel:externalSource travel:Kimnet; oldap:attachedToRole travel:Reader .
            <urn:class-test:grant:{name}> rdf:reifies <<( travel:{name} oldap:attachedToRole travel:Reader )>>;
                oldap:hasDataPermission oldap:DATA_UPDATE .""")
    with resource_transaction(native.con):
        native.con.transaction_update(Context(name=native.con.context_name).sparql_context + f"""INSERT DATA {{
          GRAPH travel:onto {{
            travel:Left rdfs:subClassOf travel:Trip .
            travel:Right rdfs:subClassOf travel:Trip .
            travel:Child rdfs:subClassOf travel:Left, travel:Right .
            travel:CycleA rdfs:subClassOf travel:Child, travel:CycleB .
            travel:CycleB rdfs:subClassOf travel:CycleA .
            travel:UnusedClass rdfs:subClassOf travel:Trip .
            travel:ForeignClass rdfs:subClassOf travel:Trip .
          }}
          GRAPH travel:data {{ {' '.join(statements[:-1])} }}
          GRAPH <https://annotation.test/foreign> {{ {statements[-1]} }}
        }}""")
    options = dict(resClass='travel:Trip', resourceIris=['travel:' + key for key in rows] + ['travel:Inherited'],
                   filter=[module.SearchFilter(Xsd_QName('travel:externalSource'), module.CompOp.EQ, Iri('travel:Kimnet'))],
                   includeProperties={Xsd_QName('travel:label')}, sortBy=[module.SortBy(Xsd_QName('travel:label'))])
    found = module.ResourceInstance.search(native.con, native.project, **options, limit=48)
    assert [str(row['iri']) for row in found] == ['travel:Cyclic', 'travel:Direct', 'travel:Inherited']
    assert [str(row['resclass']) for row in found] == ['travel:CycleA', 'travel:Trip', 'travel:Child']
    assert int(module.ResourceInstance.search(native.con, native.project, **options, countOnly=True)) == 3
    # Direct asserted types must work without a declaration anywhere in ontology.
    external = module.ResourceInstance.search(native.con, native.project,
                                               **{**options, 'resClass': 'travel:ExternalClass'})
    assert [str(row['iri']) for row in external] == ['travel:Unmodeled']
    assert module.ResourceInstance.search(native.con, native.project,
                                          **{**options, 'resClass': 'travel:UnusedClass'}) == []
    assert module.ResourceInstance.search(native.con, native.project,
                                          **{**options, 'resClass': 'travel:ForeignClass'}) == []
