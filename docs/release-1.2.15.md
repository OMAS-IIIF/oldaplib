# oldaplib 1.2.15

Resource searches and exact-class listings resolve projected list nodes on the
first page even in a fresh worker. Discovery uses the active transaction when
present. Counts and pages without candidate list IRIs skip discovery.

Third-party dependencies and Java service behavior are unchanged.

[PyPI 1.2.15](https://pypi.org/project/oldaplib/1.2.15/) matches the wheel and
source archive built from the release sources. The downloaded wheel passed
125 isolated tests and two subtests. See the [verification receipt](release-1.2.15-results.json).
