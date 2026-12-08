# oldaplib 1.2.13

Corrects slow candidate-restricted archive searches by resolving the requested
class and its schema descendants before checking instantiated classes. The prior
plan repeatedly enumerated data types. Candidate intersection, source filters,
permission checks, counts and paging are unchanged; no ACL workaround remains.

The isolated 1,200-record KIMnet-style fixture includes Datings, 24,000 metadata
reifiers, multiple grants and roles, denied controls and current permission/role
revocation. Matched first-page median improves 10,255.8→125.8 ms and count
10,231.6→98.8 ms; the corrected Flask page with structured dates takes 169.5 ms.
These are synthetic local measurements, not Production browser forecasts.
Class scope, unmodeled types, cycles and diamonds retain their behavior. See
[the acceptance detail](search_resource_candidates.md).

The patch changes no dependencies or Java service implementation. The Java build
version marker follows the library package; installed Jena remains unchanged.
API 1.2.13 will consume this release for Home acceptance. Production stays on
API/library 1.2.11; no data/model/import/schedule change is part of publication.

Build, exact-wheel checks, package hashes and publication status are recorded in
`release-1.2.13-results.json`. No installed native environment is modified by the
private wheel acceptance target.

Poetry check/build pass. The exact installed wheel passes all 77 selected
unit/native tests from copied tests outside the checkout, including the
1,200-candidate Jena/Flask fixture. Its query-helper bytes match the accepted
source. Dependencies and `poetry.lock` are unchanged.

Source commit `33cff63` and tag `v1.2.13` are pushed. Both Poetry-built artifacts
are published on PyPI; their remote SHA-256 values match the accepted local
wheel/sdist. Home activation is pending the coordinated API image release.
