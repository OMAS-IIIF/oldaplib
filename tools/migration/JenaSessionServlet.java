import jakarta.servlet.http.*;
import java.io.*;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.ExecutionException;
import org.apache.jena.atlas.json.JSON;
import org.apache.jena.fuseki.main.FusekiServer;

/**
 * Private authenticated servlet shared by the service and diagnostic probe.
 * The trusted Python peer validates OLDAP tokens with the existing TokenCodec.
 * Java checks service access and consumes only the peer's verified user IRI;
 * no JWT/password/role logic is copied here. Never expose this transport publicly.
 */
public class JenaSessionServlet extends HttpServlet {
    private static final int REQUEST_LIMIT = 256 * 1024;
    // A resource replacement may carry old and new OCR text and layout literals.
    private static final int UPDATE_LIMIT = 4 * 1024 * 1024;

    final JenaSessionEngine engine;
    final HttpClient verifier = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    final URI verificationUrl;
    final String verificationSecret;
    final String serviceSecret;
    final String bootstrapSecret;
    final String fulltextSecret;

    /** Private transport credentials are separate from end-user authorization. */
    JenaSessionServlet(JenaSessionEngine engine, URI verificationUrl, String verificationSecret,
                       String serviceSecret, String bootstrapSecret, String fulltextSecret) {
        this.engine = engine;
        this.verificationUrl = verificationUrl;
        this.verificationSecret = verificationSecret;
        this.serviceSecret = serviceSecret;
        this.bootstrapSecret = bootstrapSecret;
        this.fulltextSecret = fulltextSecret;
        if (verificationUrl == null || verificationSecret == null || verificationSecret.isBlank()
            || serviceSecret == null || serviceSecret.isBlank())
            throw new IllegalArgumentException("Explicit service credentials required");
    }

    /** Request-local diagnostics. No path, session ID, exception text or body is logged. */
    private static final class Trace {
        static final boolean verbose = "1".equals(System.getenv("OLDAP_JENA_DIAGNOSTICS"));
        final String id;
        final long start = System.nanoTime();
        String stage = "authorization";
        String failure = "none";
        long identityNanos;
        long dispatchStart;
        long dispatchNanos;
        int identityStatus;

        Trace(HttpServletRequest request) {
            String supplied = request.getHeader("X-Request-ID");
            id = supplied != null && supplied.matches("[0-9a-f]{32}")
                ? supplied : UUID.randomUUID().toString().replace("-", "");
        }

        void dispatch() {
            stage = "dispatch";
            dispatchStart = System.nanoTime();
        }

        void writing() {
            dispatchNanos = System.nanoTime() - dispatchStart;
            stage = "response";
        }

        void finish(int status) {
            if (!verbose && status < 500) return;
            long now = System.nanoTime();
            if (stage.equals("dispatch")) dispatchNanos = now - dispatchStart;
            System.err.println(String.format(Locale.ROOT,
                "jena_request request_id=%s status=%d stage=%s failure=%s identity_status=%d identity_ms=%.3f dispatch_ms=%.3f elapsed_ms=%.3f",
                id, status, stage, failure, identityStatus, identityNanos / 1e6, dispatchNanos / 1e6, (now - start) / 1e6));
        }
    }

    /** Failure injection and raw debugging are confined to the isolated probe. */
    String fulltextFault(HttpServletRequest request) { return null; }
    String commitFault(HttpServletRequest request) { return null; }
    void reportFailure(Throwable error) { }

    @Override protected void service(HttpServletRequest request, HttpServletResponse response) throws IOException {
        response.setHeader("Cache-Control", "no-store");
        // Do not inherit TRACE/OPTIONS behavior on the private credential route.
        if (!request.getMethod().equals("POST")) { response.sendError(405); return; }
        doPost(request, response);
    }

    /** Check backend service credentials, separately from any OLDAP user. */
    void authenticateService(HttpServletRequest request) {
        String supplied = request.getHeader("X-Oldap-Service-Key");
        if (supplied == null || !MessageDigest.isEqual(serviceSecret.getBytes(StandardCharsets.UTF_8),
                                                      supplied.getBytes(StandardCharsets.UTF_8)))
            throw new JenaSessionEngine.Refusal(401, "Invalid service credentials");
    }

    /** Fail closed on invalid credentials OR unavailable/malformed verification. */
    private String authenticate(HttpServletRequest request, Trace trace) throws Exception {
        authenticateService(request);
        String authorization = request.getHeader("Authorization");
        if (authorization == null || !authorization.startsWith("Bearer ") || authorization.length() > 8192)
            throw new JenaSessionEngine.Refusal(401, "Invalid access token");
        trace.stage = "identity";
        long started = System.nanoTime();
        var validation = HttpRequest.newBuilder(verificationUrl).timeout(Duration.ofSeconds(2))
            .header("X-Request-ID", trace.id)
            .header("Authorization", "Bearer " + verificationSecret)
            .header("Content-Type", "application/x-www-form-urlencoded")
            .POST(HttpRequest.BodyPublishers.ofString("token=" + URLEncoder.encode(
                authorization.substring(7), StandardCharsets.UTF_8))).build();
        try {
            var response = verifier.send(validation, HttpResponse.BodyHandlers.ofString());
            trace.identityStatus = response.statusCode();
            if (response.statusCode() != 200 || response.body().length() > 16384)
                throw new IllegalStateException("Identity service response invalid");
            var identity = JSON.parse(response.body());
            if (!identity.getBoolean("active")) throw new JenaSessionEngine.Refusal(401, "Invalid access token");
            String actor = identity.getString("sub");
            if (actor == null || !URI.create(actor).isAbsolute()) throw new IllegalStateException("Invalid verified actor");
            return actor;
        } catch (JenaSessionEngine.Refusal refusal) { throw refusal; }
        catch (Exception error) {
            // Keep the transport cause locally, without forwarding exception messages.
            trace.failure = error instanceof HttpTimeoutException ? "timeout"
                : error instanceof ConnectException ? "connect"
                : error instanceof IOException ? "io"
                : trace.identityStatus != 200 ? "identity_http" : "identity_invalid";
            trace.failure += ":" + error.getClass().getSimpleName();
            Throwable root = error;
            for (int depth = 0; depth < 8 && root.getCause() != null; depth++) root = root.getCause();
            if (root.getClass() != error.getClass()) trace.failure += ":" + root.getClass().getSimpleName();
            throw new JenaSessionEngine.Refusal(503, "Identity verification unavailable");
        } finally {
            trace.identityNanos = System.nanoTime() - started;
        }
    }

    /** Probe-only timing extension; the service emits no diagnostic headers. */
    void writeTimings(HttpServletRequest request, HttpServletResponse response, long authentication, long dispatch) { }

    /** Bound the incoming bytes even when the HTTP client streams without a length. */
    private static byte[] readBody(HttpServletRequest request, int limit) throws IOException {
        if (request.getContentLengthLong() > limit)
            throw new JenaSessionEngine.Refusal(413, "Request too large");
        byte[] bytes = request.getInputStream().readNBytes(limit + 1);
        if (bytes.length > limit) throw new JenaSessionEngine.Refusal(413, "Request too large");
        return bytes;
    }

    @Override protected void doPost(HttpServletRequest request, HttpServletResponse response) throws IOException {
        Trace trace = new Trace(request);
        int errorStatus = 0;
        try {
            long authenticationStart = System.nanoTime();
            if ("/bootstrap".equals(request.getPathInfo())) {
                // Credential login has no user token yet. A separate backend
                // credential permits read-only initialization, never mutations.
                authenticateService(request);
                String expected = bootstrapSecret;
                String supplied = request.getHeader("X-Oldap-Bootstrap-Key");
                if (expected == null || expected.isBlank() || supplied == null
                    || !MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8), supplied.getBytes(StandardCharsets.UTF_8)))
                    throw new JenaSessionEngine.Refusal(401, "Invalid bootstrap credentials");
                byte[] bytes = readBody(request, REQUEST_LIMIT);
                long authenticationNanos = System.nanoTime() - authenticationStart;
                trace.dispatch();
                String result = engine.dispatch("READ", UUID.randomUUID(), "bootstrap", new String(bytes, StandardCharsets.UTF_8));
                trace.writing();
                writeTimings(request, response, authenticationNanos, trace.dispatchNanos);
                response.setContentType("application/sparql-results+json; charset=UTF-8");
                response.getWriter().write(result);
                return;
            }
            String identity = authenticate(request, trace);
            trace.stage = "request";
            long authenticationNanos = System.nanoTime() - authenticationStart;
            String[] path = request.getPathInfo().split("/");
            if (path.length != 3) throw new JenaSessionEngine.Refusal(404, "Expected /operation/uuid");
            String operation = path[1];
            UUID id = UUID.fromString(path[2]);
            byte[] bytes = readBody(request, operation.equals("UPDATE") ? UPDATE_LIMIT : REQUEST_LIMIT);
            if (Set.of("FULLTEXT_STATE", "FULLTEXT_APPLY").contains(operation)) {
                // This is a service maintenance capability, not an OLDAP role.
                // Public API model-admin authorization must precede its future use.
                String expected = fulltextSecret;
                String supplied = request.getHeader("X-Oldap-Fulltext-Admin-Key");
                if (expected == null || expected.isBlank() || supplied == null
                    || !MessageDigest.isEqual(expected.getBytes(StandardCharsets.UTF_8), supplied.getBytes(StandardCharsets.UTF_8)))
                    throw new JenaSessionEngine.Refusal(403, "Fulltext administration credential required");
                String injection = fulltextFault(request);
                trace.dispatch();
                String result = engine.fulltext(operation, new String(bytes, StandardCharsets.UTF_8), injection);
                trace.writing();
                writeTimings(request, response, authenticationNanos, trace.dispatchNanos);
                response.setContentType("application/json; charset=UTF-8");
                response.setHeader("Cache-Control", "no-store");
                response.getWriter().write(result);
                return;
            }
            String fault = commitFault(request);
            // Test-only fault injection: 503 models an unavailable commit response.
            if (operation.equals("COMMIT") && "before".equals(fault)) {
                response.sendError(503);
                return;
            }
            trace.dispatch();
            String result = engine.dispatch(operation, id, identity, new String(bytes, StandardCharsets.UTF_8));
            // Opt-in diagnostics on this isolated authenticated probe only.
            // Dispatch includes parsing, dataset access and result serialization;
            // it must not be described as pure query evaluation time.
            trace.writing();
            writeTimings(request, response, authenticationNanos, trace.dispatchNanos);
            if (operation.equals("COMMIT") && "yes".equals(fault)) {
                response.sendError(503);
                return;
            }
            response.setContentType("text/plain; charset=UTF-8");
            response.getWriter().write(result);
        } catch (Exception error) {
            Throwable cause = error instanceof ExecutionException ? error.getCause() : error;
            reportFailure(cause);
            int status = cause instanceof JenaSessionEngine.Refusal refusal ? refusal.status :
                cause instanceof IOException ? 503 : 400;
            errorStatus = status;
            if (trace.failure.equals("none")) trace.failure = cause.getClass().getSimpleName();
            response.sendError(status, cause instanceof JenaSessionEngine.Refusal ? cause.getMessage() : "Invalid request");
        } finally {
            trace.finish(errorStatus == 0 ? response.getStatus() : errorStatus);
        }
    }

}
