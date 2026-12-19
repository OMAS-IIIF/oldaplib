# Tracing Jena reads

The API assigns an opaque request ID. The Python transport forwards it to
Jena, which forwards it to the identity callback. Calls outside the API get a
new ID per transport call. One API request may make several Jena calls.
The ID is independent of transaction IDs, authorization and idempotency.

Failures at the HTTP 5xx or transport level are logged by default. To include
successes in an isolated run, set `OLDAP_JENA_DIAGNOSTICS=1` before starting
each process. Correlate the following records by `request_id`.

| Record | Interpretation |
| --- | --- |
| `jena_http` | Flask route template, API or identity, response status and elapsed time |
| `jena_transport` | Operation and HTTP status, or status 0 for a local timeout or transport failure |
| `jena_request` | Servlet stage, failure category, identity response status, identity time, dispatch time and total time |

Times are in milliseconds. Identity status 0 means no HTTP response was
recorded, including cases where verification was never attempted. A failure
at stage `identity` precedes database dispatch. Dispatch includes queueing,
parsing, execution and serialization. A recorded network error does not prove
whether a write committed. Tracing does not alter retries or timeouts.

The diagnostic records omit literal request paths, bodies, SPARQL, secrets
and exception messages. Existing HTTP access logs are separate.

## Connection lifetime

The generated service launcher sets `-Djdk.httpclient.keepalive.timeout=1`
for the service JVM. This limits idle reuse in the JDK HTTP client, including
the identity callback. Keep the verifier's Gunicorn keep-alive above this
value (currently two seconds). A new burst after a pause can require a fresh
TCP connection. The two-second connect and request deadlines are unchanged.
No retries are added. Rebuild the distribution to update the launcher.

## Reproduce on loopback

Use the sibling API virtual environment with Gunicorn, the sibling setup
checkout, JDK 25 or newer and the reviewed Fuseki 6.3.0 input. From oldaplib,
set JAVA_HOME and FUSEKI_HOME and choose a new distribution directory.

```sh
python3 services/jena/build.py --java-home "$JAVA_HOME" --fuseki-home "$FUSEKI_HOME" --output "$DIST"
for seconds in 2 10; do
    ../oldap-api/.venv/bin/python services/jena/check_read_diagnostics.py \
        --distribution "$DIST" --idle-rounds 6 --keep-alive "$seconds" --strict
done
../oldap-api/.venv/bin/python services/jena/check_read_diagnostics.py \
    --distribution "$DIST" --idle-rounds 6 --concurrency 16 --strict
```

The test owns temporary credentials, an empty dataset, a private verifier
and a Java process. A Flask test route sends an authenticated ASK through
the actual Python transport. After cold and parallel reads, bursts of eight
follow idle intervals around Gunicorn's two-second default. The test then
stops only its own verifier, checks for a 503, restarts it and checks recovery.
The controlled failure is counted separately. Intermittent failures depend on
scheduling. The 16-worker run also checks pauses around one second.
Use `--strict` to fail on any unexpected read error. Omit it when collecting
baseline failures from a distribution with the previous launcher.
A longer keep-alive moves the expiry boundary and is only a diagnostic control.

## Before changing the launcher, 2026-12-19

Two network-isolated Linux ARM64 containers used the same instrumented build,
Temurin 25, the API 1.2.18 runtime with local sources, and Gunicorn 27.0.1
with one worker and two threads. Each ran one cold read, 80 concurrent reads
and 30 bursts of eight reads after pauses. The separate deliberate outage
and recovery are excluded from the table.

| Verifier keep-alive | Reads | Unforced 503 responses |
| --- | ---: | ---: |
| 2 seconds | 321 | 19 |
| 10 seconds | 321 | 0 |

All 19 failures followed 1.99-second pauses. The Java callback failed in
0.811–3.368 ms with no HTTP response and no matching Flask identity record.
Eleven had a SocketException root cause, seven EOFException and one IOException.
None reached dataset dispatch. An earlier two-second run also failed 12 times
in 289 reads. Both controls with the verifier stopped failed closed and
recovered after restart. These measurements support a connection expiry race.
The original production logs lack the IDs needed to establish the same cause.

## Launcher comparison, 2026-12-19

The same isolated environment and identical service jar were used for
both launchers. The 16-worker case includes nine extra bursts.

| JDK idle limit | Gunicorn keep-alive | Workers issuing reads | Reads | Unexpected errors |
| --- | --- | ---: | ---: | ---: |
| Previous default | 2 s | 8 | 321 | 8 |
| 1 s | 2 s | 8 | 321 | 0 |
| 1 s | 2 s | 16 | 705 | 0 |
| 1 s | 10 s | 8 | 321 | 0 |

All eight baseline errors were 503s following 1.99-second pauses.
Each controlled outage returned 503 followed by 200 after recovery.
These are synthetic reads targeting expiry boundaries. The observed error
rates do not estimate production traffic or rule out other failure modes.
