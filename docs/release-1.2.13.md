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
API 1.2.13 consumes this release and is verified on Home and Production.
No data/model/import/schedule change is part of publication or promotion.

Build, exact-wheel checks, package hashes and publication status are recorded in
`release-1.2.13-results.json`. No installed native environment is modified by the
private wheel acceptance target.

Poetry check/build pass. The exact installed wheel passes all 77 selected
unit/native tests from copied tests outside the checkout, including the
1,200-candidate Jena/Flask fixture. Its query-helper bytes match the accepted
source. Dependencies and `poetry.lock` are unchanged.

Source commit `33cff63` and tag `v1.2.13` are pushed. Both Poetry-built artifacts
are published on PyPI; their remote SHA-256 values match the accepted local
wheel/sdist. Home activation is verified with the exact accepted API index.

Only API and identity containers changed on Home; six other container IDs,
Jena 1.2.9, frontend 0.1.63 and all timer properties remain unchanged. Health and
the final no-change plan pass. Browser pagination, mobile navigation, detail/back
and KIMnet filtering pass with unchanged counts (427 objects, 15 events, 673 media;
KIMnet five objects/seven media). A read-only request with 1,200 candidate IRIs
(five existing plus 1,195 nonexistent controls) correctly returns/counts five,
with a 303.1 ms median page request. This is not 1,200 stored Home objects; that
scale and permission coverage comes from the separate disposable fixture.

Three fresh browser contexts with images blocked equally show first results at
461.8→486.0 ms (no meaningful improvement) and supplemental completion at
1,517.3→794.7 ms. No content import, model update, schedule change or Production
access occurred. [Coordinated deployment and rollback evidence](../../oldap-setup/docs/home-candidate-fix-20261208.md).

Production promotion after Home acceptance reused the exact API/library 1.2.13
index and frontend 0.1.63 image. API/Jena health and the final no-change plan pass;
only API, identity and frontend changed. Five sibling container IDs and all timer
state were retained. No content writes, imports or model changes occurred.

The KIMnet filter completes in 1,711.6 ms and shows 971 objects and 1,144 media.
All 971 distinct identifiers were checked across all 21 API pages against the
original candidate set, with count 971 and 11 rows on the final page. Median API
page time is 489.9 ms (maximum 613.0 ms). UI pages 1/2/21, ordinary archive paging,
detail/back and mobile navigation pass. Overall counts remain 1,394 objects,
15 events and 1,810 media.

Three fresh anonymous browser contexts with images blocked equally measured
first results 8,314.7→514.6 ms and completed supplements 8,315.4→1,583.9 ms.
These exclude image delivery. Home was not changed by the Production rollout.
[Production deployment and rollback evidence](../../oldap-setup/docs/production-candidate-fix-20261208.md).
