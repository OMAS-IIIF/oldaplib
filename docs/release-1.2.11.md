# oldaplib 1.2.11

Resource construction now accepts omitted or empty properties whose model has
an explicit `minCount=0`. Previously the truthy `Xsd_integer(0)` model wrapper
could cause a missing-property KeyError or reject an empty optional collection.
The fix applies to direct and inherited properties. Required properties,
maximum cardinality and supplied-value validation retain their existing behavior.

Seven offline regressions construct actual PropertyClass/Xsd_integer values and
cover omission, clearing, deletion, collection mutations, maximum cardinality and
invalid IRIs. Together with IRI alias and observable-set regressions, 24 selected
tests pass from both source and the exact installed wheel. Poetry check/build pass.
Two separately attempted existing default-role tests have unrelated
connection-fixture errors (missing `in_transaction`); they are not claimed as
passing acceptance.

Dependencies and lock resolution are unchanged. The Java build version marker
follows the package release, but this Python-only fix does not change Java
implementation or require a Java service replacement. The source commit and v1.2.11 tag are pushed; Poetry-built wheel and sdist are
published on PyPI and their remote hashes match the accepted local artifacts.
Home and Production API/library 1.2.11 are active and verified. See [release evidence](release-1.2.11-results.json).

Production activation on 2026-12-08 is recorded in the [coordinated deployment receipt](../../oldap-setup/docs/production-kimnet-deployment-20261208.json). The minimum-only model update passed backup, full semantic readback and zero-operation replay, preserving maximum one and the taxonomy target. Java Jena 1.2.9 and Redis were unchanged. The KIMnet timer remained stopped at deployment handoff; metadata reconciliation and timer resumption are separate follow-on work and are not claimed by this receipt.
