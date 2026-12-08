# Candidate-restricted resource search

`ResourceInstance.search(..., resourceIris=[...])` intersects root candidates with
ordinary class/filter checks and authorization before counts, sorting and paging.
It supports two-stage consumers which resolve cross-resource matches first and
hydrate only a bounded result page. It does not grant permission, bypass project
scope, or trust the readability of a previously collected candidate set.

The parameter is optional and appended to the existing signature. `None` retains
the unrestricted behavior; `[]` matches nothing. A candidate list can be used
without `resClass`. At most 10,000 entries are accepted before deduplication;
entries must be validated IRIs or qualified names, with no whitespace or unsafe
RDF token characters. Duplicate lexical identifiers are removed in first-seen
order. Candidate order does not define result order: ordinary sorting and the
resource-IRI tie breaker still apply.

The shared query match contains `VALUES ?res`; page projection follows the
bounded distinct-resource subquery. Counts use the same candidate/ACL/filter
match, ignoring pagination. Restricted Jena searches use direct permission
lookups rather than the broad grant scan; asserted resource membership, current
reader role membership and minimum `DATA_VIEW` grant are all retained. GraphDB
uses its existing permission syntax with the same restriction.

A composed search exceeding 10,000 candidates must partition its index or use a
more selective backend filter; independently paging arbitrary chunks and
concatenating results is not a globally sorted page. Candidate snapshots are not
transactional snapshots across API calls: later calls recheck current access.

Verification: `oldaplib/test/test_search_resource_iris.py` covers both backend
query dialects, counts/pages, empty/duplicate sets and lexical/bound validation.
It uses mocked query responses and does not replace service-level authorization
acceptance. The HTTP contract is documented in the sibling API's
`doc/search_resource_candidates.md`.

## Disposable Jena acceptance

`test_search_resource_iris_native.py` passes two combined library/API tests against
actual pinned Jena 6.3.0 queries on owned temporary TDB storage. Coverage includes
mixed readable/hidden/foreign/wrong-class candidates, multivalued rows, ordered
second pages, counts, empty sets, resource grant and reader role revocation. The
Flask test client uses the real disposable query connection; service HTTP
transport is not part of this test. Available local OpenJDK 27.0.1.1 compiled and
ran the existing fixture; no runtime installation or service change was needed.
See `search-resource-candidates-acceptance.json` for the reproducible result.

The coordinated frontend is now locally verified and the native API-only restart
has activated the editable checkouts. No Home/Production service or data changed.
See `../../FasnachtsPage/docs/archive-overview-paging.md` for integration and timing.

## Local scale correction after the Production rollback

The initial grant-lookup hypothesis was not supported by controlled comparisons.
The bottleneck was `class_choices`: it enumerated all instantiated data types
before testing their ancestry. With 1,200 dated candidates the old generated
query spent seconds in this step. Replacing only that step in an isolated probe
removed most of the cost; changing ACL lookup alone did not help.

The corrected helper starts with the requested class and its schema descendants,
then uses an indexed existence check to retain only classes instantiated in the
selected data graph. Direct classes without a schema declaration still match;
`DISTINCT` handles cycles and diamond inheritance. Variable targets retain the
existing correlated filter. Search authorization, source filters, candidate
intersection, counts and paging are unchanged. No ACL-query experiments remain.

`test_search_resource_iris_scale_native.py` uses 1,200 synthetic KIMnet UUID
records, structured Dating values, 24,000 additional metadata reifiers, multiple
reader roles and grants, and adversarial candidates. The request includes both
`resourceIris` and a source-IRI equality filter, matching the archive workflow.
It checks 48-row pages, counts, duplicate grants and candidates, wrong sources,
classes/graphs, exact `DATA_VIEW`, insufficient grants, orphan memberships,
permission downgrades and resource/reader-role revocation. The actual Flask
route also expands structured dates through the disposable Jena connection.
A separate native test covers class cycles, diamonds, direct unmodeled types,
unused classes and foreign-schema boundaries.

On the matched final fixture, three pre-revocation samples per variant measured:

| Operation | Original median | Corrected median |
|---|---:|---:|
| First 48-row page | 10,255.8 ms | 125.8 ms |
| Distinct count | 10,231.6 ms | 98.8 ms |

The corrected Flask page with structured date expansion took 169.5 ms. All
corrected permission/revocation and native class cases passed (two tests, 7.69 s).
Another 75 targeted library/API and existing native regression tests pass.
The original receipt deliberately records only the three page/count samples,
not a complete baseline acceptance run. The test-file and objectfactory hashes
match between variants; only the class-selection helper differs. The baseline
helper is saved from commit `f2fca43`, not imported from the corrected checkout.

Measurements and fixture/source hashes are recorded in
`search-resource-candidates-scale-baseline.json` and
`search-resource-candidates-scale-acceptance.json`. These are local synthetic
query/API measurements, not browser timings or a Production copy. The previous
Production timeout is not a locally reproduced 60-second duration. No Home or
Production access, service restart, data import or package publication is needed.

Run the native acceptance using the same pinned Fuseki/JDK setup documented
above, with `OLDAP_CANDIDATE_SCALE_RECEIPT=<output.json>` and:

```sh
PYTHONPATH=../oldaplib:../oldap-api ../oldap-api/.venv/bin/python -m pytest \
  oldaplib/test/test_search_resource_iris_scale_native.py -q -s
```

The fixture starts and reaps its own socket-free Java process. A 30-second query
watchdog terminates only that owned process. Baseline comparison uses explicit
saved pre-fix `objectfactory.py` and `jena_entailment.py` modules; see the test
module's environment-variable documentation. Never substitute a configured
service connection for this fixture.
