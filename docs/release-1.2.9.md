# oldaplib 1.2.9

This patch versions the Java service's bounded update-size correction. Authenticated
SPARQL UPDATE bodies now accept up to 4 MiB, including atomic replacements that
carry both previous and renewed OCR text/layout literals. Other request bodies
retain the 256 KiB limit. Declared-length and streamed requests are bounded before
dispatch; oversized bodies receive HTTP 413.

The Python library API and dependency lock are unchanged from 1.2.8. Installing
the Python package alone does not replace the Java service: deploy the matching
rebuilt service artifact separately through the existing controlled workflow.
The complete Java service 1.2.9 has now been separately activated on Home and
production. Both report ready health; final deployment plans require no changes.
Per-target evidence and rollback paths are recorded in the release receipt.

The installed wheel passes 35 isolated permission, data-model and reifier tests.
The rebuilt service is checked against owned storage, including body boundaries,
transaction replay/expiry, crash recovery, private routes and fulltext recovery.
See [release evidence](release-1.2.9-results.json) for exact artifact hashes and
packaged-service results.
