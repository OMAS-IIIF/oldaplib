# oldaplib 1.2.10

Long credential-backed Jena jobs previously stopped when their initial access
JWT expired (default: 15 minutes). Clients can now opt into a credential-provider
callback that re-proves the password and exactly unchanged identity, authVersion
and grants before expiry. Token-only connections cannot renew. See the
[renewal contract](migration/jena-credential-renewal.md).

Renewal preserves transaction identity and never replays a mutation. Local
renewal failure before BEGIN or transaction end does not invent uncertain
ownership. ABORT/STATUS may still use a valid original token to clean up an
already owned session; an expired token requires fresh credential proof.

The Python patch does not change Java implementation or require replacing the
deployed 1.2.9 service. Dependencies and lock resolution are unchanged. The
consuming harvester opts in and is deployed separately.

Source and exact installed wheel each pass 93 isolated tests plus 9 subtests,
including authentication, revocation, HTTP pooling and transaction failures.
Independent review passed. All 50 consuming-harvester disposable API/Jena checks
passed, including actual two-second token expiry, same-session UPDATE/COMMIT
without replay and independent readback. The exact accepted wheel and sdist are
published on PyPI; downloaded SHA-256 hashes match.
[Release evidence](release-1.2.10-results.json) retains hashes and verification paths.
