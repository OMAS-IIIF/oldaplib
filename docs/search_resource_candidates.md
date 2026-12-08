# Candidate-restricted resource search

`ResourceInstance.search(..., resourceIris=[...])` restricts root candidates before
ordinary class/filter checks, authorization, distinct counts, sorting and paging.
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
