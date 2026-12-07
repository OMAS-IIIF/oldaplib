# Credential renewal for long-running Jena clients

Long-running credential-backed clients can opt into short-lived access-token
renewal with `JenaConnection(..., credential_provider=...)` from oldaplib 1.2.10.
Without this option, existing bearer-token and credential connections retain their
original token lifetime. No global lifetime or service authentication setting changes.

```python
from pathlib import Path
from oldaplib.src.jena_connection import JenaConnection

password_file = Path("/run/secrets/oldap.password")
connection = JenaConnection(
    userId="batch-user",
    credentials=password_file.read_text().strip(),
    credential_provider=lambda: password_file.read_text().strip(),
)
```

The zero-argument callback returns a nonempty password for the initial user.
Initial authentication still uses `credentials`. Anonymous logins and connections
constructed with a bearer token cannot supply a renewal callback. Prefer a
protected file or another credential provider over retaining plaintext in a closure.
The connection does not retain returned passwords or log callback exceptions.

Before an authenticated request near expiry, the client rereads the user through
its configured private bootstrap channel and proves the current password with
bcrypt. The user must still be active, with exactly the original identifier, IRI,
`authVersion`, project permissions and role grants. Changed authority fails closed;
a new explicit connection is required so previously completed model permission
checks cannot authorize a request under different claims. No refresh-token secret
is required, and existing token-only callers gain no renewal authority.

Renewal keeps the same transaction/session identifier and never retries the
requested operation. ABORT and STATUS may use the original token while it is
still valid, allowing cleanup or reconciliation after a failed proactive renewal;
this never authorizes a new mutation or bypasses server authentication. It can renew an unchanged actor during an active transaction
or before a status reconciliation. BEGIN renewal happens before transaction
ownership is registered; COMMIT/ABORT renew before marking an end attempt uncertain; bootstrap requests never recursively renew. Token expiry
in transit, rejected requests and uncertain commit outcomes retain the existing
no-replay behavior. Renewal failure never abandons an already owned transaction.

Tests: `poetry run pytest -q oldaplib/test/test_jena_credential_renewal.py
oldaplib/test/test_jena_connection.py oldaplib/test/test_jena_http_pool.py`.
These isolated tests use synthetic credentials and mocked transport. The consuming
harvester's disposable Jena acceptance additionally exercises short token lifetimes
against the actual identity service and transaction endpoints.

This is a Python transport correction. It does not require changing the deployed
Java service's 1.2.9 protocol, datasets or authentication settings.
