# oldaplib 1.2.8

Users with ADMIN_MODEL on a project can now create and modify its data model and
resource classes. Both permission checks look up grants by the project IRI.
Earlier versions used the project short name, which rejected legitimate writes
unless the user also had system-wide administration rights.

API consumers must install this library update to use the corrected checks.
