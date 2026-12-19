# oldaplib 1.2.16

Jena reads carry opaque request IDs through the transport and identity callback.
The service launcher retires idle JDK HTTP connections after one second, ahead
of Gunicorn's two-second default. Request deadlines and retries are unchanged.
Rebuild the Jena service separately to activate the launcher and servlet changes.
See the [diagnostic checks](../services/jena/read-diagnostics.md).
