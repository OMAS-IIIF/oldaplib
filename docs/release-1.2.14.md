# oldaplib 1.2.14

Adds atomic cataloguing of an existing local library image. The command retains
its IRI, binary asset, compatible incoming references and read access, and links
the selected archive unit. It validates the source revision and runs publication
and legacy access-mode repair in the same transaction. See
[Archive publication](archive_publication.md#cataloguing-library-images).

The version markers follow the package release. Third-party dependencies and
Java service behavior are unchanged.

[PyPI 1.2.14](https://pypi.org/project/oldaplib/1.2.14/) is published from tag
`v1.2.14`. Wheel and sdist hashes match the accepted build. A fresh public wheel
installation passed all 63 selected archive tests, including catalogue access
retention. See [release verification](release-1.2.14-results.json).
