# oldaplib 1.2.12

Adds optional `resourceIris` candidate restriction to structured resource search.
The bounded, validated list narrows candidates before ordinary permissions,
filtering, counting, sorting and resource-level paging. Empty lists match no
resources; the explicit restriction never grants access. This supports the
paged archive overview without embedding application-specific query semantics
in the API or frontend. See [candidate contract](search_resource_candidates.md).

Verification: 39 selected isolated tests plus eight subtests pass from source and
the exact installed wheel, including validation/injection controls, candidate
query placement, existing Jena bulk/permission behavior and optional cardinality.
The earlier two disposable Jena/Flask acceptance cases cover real ACLs,
multivalued pages, counts, empty candidates and revocation; their receipt is
[retained here](search-resource-candidates-acceptance.json). Poetry check/build pass.
Installed-wheel checks use a private target directory and copied tests outside
the checkout; no active native Python environment was modified.

Third-party dependencies and lock resolution are unchanged. Only the Python
library behavior changes. The Java build version marker follows the package
version; no Java service implementation or installed Jena artifact changes.
The coordinated API release consumes 1.2.12; tools and harvesters need no update
for this additive search argument. Home now runs API/library1.2.12 with frontend0.1.63;
Production is back on API/library1.2.11 after the promotion below was rejected. Publication hashes and source identity are in
`release-1.2.12-results.json`.

Source commit `5b010d9` and tag `v1.2.12` are pushed. Poetry-built wheel and
sdist are published on PyPI; remote SHA-256 values match the accepted local
artifacts. Home activation is verified: API healthy, Jena ready, and archive browser checks
passed. Only API/identity/frontend containers changed; Java Jena1.2.9 and Redis
remained running. No data/model/import/schedule changes were made. See the
[coordinated Home receipt](../../oldap-setup/docs/home-archive-paging-20261208-results.json).

Production promotion on 2026-12-08 reused the Home-accepted images but failed
acceptance: the KIMnet filter's 971-candidate object request remained loading
beyond 60 seconds. The browser timeout does not establish eventual backend query
duration. The guarded rollback restored the original API/library 1.2.11 and
frontend 0.1.62 images; API/Jena health and the 971-object/1,144-media KIMnet view
passed afterward. Five sibling container IDs and timer properties were retained;
Home remains on 1.2.12. See the [rollout and rollback receipt](../../oldap-setup/docs/production-archive-paging-20261208-results.json).

The likely bottleneck is the candidate-specific ACL plan in
`objectfactory.py`: it selects a partially bound reified triple lookup instead
of the existing independent grant-extraction subquery. This remains a code-based
diagnosis pending a disposable large-candidate benchmark. Before re-release,
reproduce with at least 1,000 candidates, evaluate reuse of the existing grant
scan, and retain count/page, current-role and revocation acceptance. No fix or
new package was produced during this rollback.
