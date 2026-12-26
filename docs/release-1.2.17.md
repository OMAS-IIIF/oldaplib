# oldaplib 1.2.17

Decimal resource values now validate against integer SHACL bounds. Explicit
numeric bound types survive model reads and writes, including changes that
keep the numeric value. Existing models require no migration.

Resource updates verify stored RDF values before committing. Archive review
rejects self-links, and reviewed returns support model3d assets.
