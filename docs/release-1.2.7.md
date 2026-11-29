# oldaplib 1.2.7

Archive managers can review and return published local media to private staging.
The transaction verifies the current relationships and permissions, applies the
destination's private grants, and preserves the original asset identity and
catalogue metadata for recataloguing. Other uses can block the return.

Property history remains available after folder deletion. An empty folder with
only property-history links in its project's history graph can now be deleted.
Current links or attached media continue to block deletion.

The API needs this library to expose the return workflow. This patch changes
the Python library and uses the existing Jena service protocol.
