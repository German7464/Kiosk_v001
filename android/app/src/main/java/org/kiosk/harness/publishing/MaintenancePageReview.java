package org.kiosk.harness.publishing;

import java.io.File;
import java.io.IOException;
import java.net.URI;
import java.nio.file.Files;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Supplier;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.delivery.MaintenanceLanRoute;
import org.kiosk.harness.delivery.PageReleaseProtocol;
import static org.kiosk.harness.delivery.DeliveryJson.*;
import static org.kiosk.harness.delivery.DeliveryProtocol.*;

/**
 * In-app trusted final review held by the Maintenance host. The exact candidate
 * lives only in memory here, never in an Activity extra, exported component,
 * local URL, DOM or log. The remote WebView can initiate a review but can never
 * sign, choose targets or approve.
 */
public final class MaintenancePageReview {
    private final PublisherState state;
    private final PublisherKey key;
    private final Map<String, Object> authority;
    private final File authorityFile;
    private final long policyVersion;
    private final String contentOrigin;
    private final String maintenanceOrigin;
    private final String maintenanceCa;
    private final Supplier<MaintenanceLanRoute> route;

    private String token, planId, revision;
    private long expires;
    private int targetCount;
    private Map<String, Object> document;
    private Map<String, PageReleaseProtocol.Files> files;
    private Map<String, Object> facts;
    private String phase = "idle";

    public MaintenancePageReview(PublisherState state, PublisherKey key,
            Map<String, Object> authority, long policyVersion, String contentOrigin,
            String maintenanceOrigin, String maintenanceCa, File authorityFile)
            throws IOException {
        this(state, key, authority, policyVersion, contentOrigin, maintenanceOrigin, maintenanceCa,
                authorityFile, () -> null);
    }

    private MaintenancePageReview(PublisherState state, PublisherKey key,
            Map<String, Object> authority, long policyVersion, String contentOrigin,
            String maintenanceOrigin, String maintenanceCa, File authorityFile,
            Supplier<MaintenanceLanRoute> route) throws IOException {
        if (state == null || key == null || authority == null
                || authorityFile == null || !authorityFile.isFile()) {
            refuse("review_authority_missing");
        }
        need(policyVersion >= 0);
        NativePageProtocol.origin(contentOrigin);
        NativePageProtocol.origin(maintenanceOrigin);
        need(!maintenanceCa.isEmpty());
        this.state = state;
        this.key = key;
        this.authority = authority;
        this.authorityFile = authorityFile;
        this.policyVersion = policyVersion;
        this.contentOrigin = contentOrigin;
        this.maintenanceOrigin = maintenanceOrigin;
        this.maintenanceCa = maintenanceCa;
        this.route = route;
    }

    /** Verify the already-installed authority bundle and bind the in-app reviewer to it. */
    public static MaintenancePageReview fromInstalled(PublisherState state, PublisherKey key,
            Map<String, Object> storedBundle, String contentOrigin, String maintenanceOrigin,
            String maintenanceCa, File authorityFile) throws Exception {
        return fromInstalled(state, key, storedBundle, contentOrigin, maintenanceOrigin, maintenanceCa,
                authorityFile, () -> null);
    }

    public static MaintenancePageReview fromInstalled(PublisherState state, PublisherKey key,
            Map<String, Object> storedBundle, String contentOrigin, String maintenanceOrigin,
            String maintenanceCa, File authorityFile, Supplier<MaintenanceLanRoute> route) throws Exception {
        keys(storedBundle, "root_spki", "root_sha256", "policy", "chain", "group_id", "origin");
        java.security.PublicKey root =
                PublisherAuthority.publicKey(str(storedBundle, "root_spki"));
        need(LocalView.digest(root.getEncoded()).equals(str(storedBundle, "root_sha256")));
        long floor = state.policyFloor();
        Map<String, Object> policy = PublisherAuthority.policy(obj(storedBundle, "policy"), root,
                str(storedBundle, "group_id"), str(storedBundle, "origin"), now(), floor);
        PublisherAuthority.Permission permission = PublisherAuthority.permission(
                array(storedBundle.get("chain")), root, policy, now());
        need(PublisherAuthority.keyId(permission.key())
                .equals(PublisherAuthority.keyId(key.publicKey())));
        long version = num(PublisherAuthority.verified(
                obj(storedBundle, "policy"), root, "policy"), "version");
        return new MaintenancePageReview(state, key, storedBundle, version, contentOrigin,
                maintenanceOrigin, maintenanceCa, authorityFile, route);
    }

    public synchronized String phase() {
        return phase;
    }

    /** Open the exact ticket, independently verify every byte and build the review projection. */
    public synchronized byte[] open(String handoffUrl, String locale, long now) throws Exception {
        try {
            discardCandidate(false);
            URI uri = new URI(handoffUrl);
            need("kiosk".equals(uri.getScheme()) && "roaming".equals(uri.getHost())
                    && "/page".equals(uri.getRawPath()) && uri.getRawQuery() == null
                    && uri.getRawFragment() != null && uri.getRawUserInfo() == null);
            NativePageProtocol.Handoff handoff =
                    NativePageProtocol.handoff(NativePageProtocol.fragment(uri.getRawFragment()), now);
            need(handoff.contentOrigin().equals(contentOrigin));
            need(handoff.maintenanceOrigin().equals(maintenanceOrigin));
            Map<String, Object> current = currentAuthority();
            token = handoff.token();
            expires = handoff.expires();
            CandidateClient client = client();
            Map<String, Object> value =
                    NativePageProtocol.openValue(token, contentOrigin, maintenanceOrigin);
            Map<String, Object> approval = PublisherEnvelope.sign(key, "page-review-open", value);
            Map<String, Object> opened = client.nativeOpen(approval, array(current.get("chain")));
            Map<String, Object> plan = PublisherReview.reviewPageDocument(opened, now, state.heads(),
                    PageReleaseProtocol.SHIPPED_JS_SHA256, PageReleaseProtocol.SHIPPED_CSS_SHA256);
            verifyPageAuthority(plan, current);
            Map<String, PageReleaseProtocol.Files> artifacts = client.nativePageArtifacts(opened);
            Map<String, Object> summary = PublisherReview.pageReviewSummary(opened, artifacts, now,
                    state.heads(), PageReleaseProtocol.SHIPPED_JS_SHA256,
                    PageReleaseProtocol.SHIPPED_CSS_SHA256);
            need(str(summary, "publisher_device_id")
                    .equals(PublisherAuthority.keyId(key.publicKey())));
            document = opened;
            files = artifacts;
            facts = summary;
            planId = str(summary, "plan_id");
            revision = str(summary, "revision_sha256");
            targetCount = array(summary.get("targets")).size();
            if (targetCount < 1 || targetCount > ReviewProjection.MAX_TARGETS) {
                refuse("review_projection_unavailable");
            }
            phase = "review";
            return ReviewProjection.review(document, facts, files, locale);
        } catch (Exception failure) {
            discardCandidate(false);
            phase = "refused";
            return ReviewProjection.failure(locale, reason(failure));
        }
    }

    /** Native-only editor admission. The server resolves and revalidates the issuing session. */
    public synchronized void openEditor(String handoffUrl, long now) throws Exception {
        URI uri = new URI(handoffUrl);
        need("kiosk".equals(uri.getScheme()) && "roaming".equals(uri.getHost())
                && "/editor".equals(uri.getRawPath()) && uri.getRawQuery() == null
                && uri.getRawFragment() != null && uri.getRawUserInfo() == null
                && uri.getPort() == -1);
        NativePageProtocol.Handoff handoff =
                NativePageProtocol.handoff(NativePageProtocol.fragment(uri.getRawFragment()), now);
        need(handoff.contentOrigin().equals(contentOrigin));
        need(handoff.maintenanceOrigin().equals(maintenanceOrigin));
        Map<String, Object> current = currentAuthority();
        verifyBundle(current, state.policyFloor());
        Map<String, Object> value = NativePageProtocol.editorOpenValue(
                handoff.token(), contentOrigin, maintenanceOrigin);
        Map<String, Object> approval = PublisherEnvelope.sign(key, "page-editor-open", value);
        Map<String, Object> body = NativePageProtocol.openBody(
                approval, array(current.get("chain")));
        new CandidateClient(maintenanceOrigin, handoff.token(), maintenanceCa, route.get())
                .nativeEditorOpen(body);
    }

    /** Full review projection with the transient submitting state; never signs. */
    public synchronized byte[] submitting(String locale) throws Exception {
        if (document == null || files == null || facts == null) return null;
        return ReviewProjection.submitting(document, facts, files, locale);
    }

    /** Explicit local consent. Re-verifies every fact, signs once, submits once. */
    public synchronized byte[] confirm(String locale, long now) throws Exception {
        if (!"review".equals(phase) || document == null || files == null || token == null) {
            return ReviewProjection.refused(locale, "approval_refused");
        }
        phase = "submitting";
        try {
            // Expiry is its own stable refusal so the surface can say "expired"
            // instead of the generic unavailable text.
            if (!(expires > now)) {
                phase = "expired";
                return ReviewProjection.expired(locale);
            }
            Map<String, Object> current = currentAuthority();
            Map<String, Object> plan = PublisherReview.reviewPage(document, files, now,
                    state.heads(), PageReleaseProtocol.SHIPPED_JS_SHA256,
                    PageReleaseProtocol.SHIPPED_CSS_SHA256);
            verifyPageAuthority(plan, current);
            NativePageProtocol.openValue(token, contentOrigin, maintenanceOrigin);
            Map<String, Object> approval = PublisherEnvelope.signPage(key, plan);
            String identity = str(plan, "id");
            Map<String, Object> body = NativePageProtocol.approveBody(identity, approval,
                    array(current.get("chain")), true);
            state.recordPending(identity, approval, array(current.get("chain")),
                    LocalView.digest(PublisherAuthority.canonical(document)));
            return submit(locale, body, identity, now);
        } catch (Exception failure) {
            discardCandidate(true);
            phase = "refused";
            return ReviewProjection.failure(locale, reason(failure));
        }
    }

    /** Lost-response retry: exactly the stored approval, never a new signature or plan. */
    public synchronized byte[] retry(String locale, long now) throws Exception {
        if (!"pending_retry".equals(phase) || token == null || expires <= now) {
            phase = "expired";
            return ReviewProjection.expired(locale);
        }
        try {
            Map<String, Object> pending = state.pending();
            if (pending.isEmpty() || !pagePending(pending)) {
                phase = "refused";
                return ReviewProjection.refused(locale, "approval_refused");
            }
            phase = "submitting";
            String identity = str(pending, "id");
            Map<String, Object> approval = obj(pending, "approval");
            Map<String, Object> body = NativePageProtocol.approveBody(identity, approval,
                    array(pending.get("chain")), true);
            return submit(locale, body, identity, now);
        } catch (Exception failure) {
            phase = "refused";
            return ReviewProjection.failure(locale, reason(failure));
        }
    }

    public synchronized byte[] cancel(String locale) throws Exception {
        discardCandidate(true);
        phase = "cancelled";
        return ReviewProjection.cancelled(locale);
    }

    public synchronized void discard() {
        discardCandidate(true);
        phase = "idle";
    }

    private byte[] submit(String locale, Map<String, Object> body, String identity, long now)
            throws Exception {
        try {
            Map<String, Object> accepted = client().nativeApprove(body);
            state.commit(identity, policyVersion);
            long generation = generation(accepted);
            // The approved projection keeps the exact reviewed facts; the local UI
            // schema requires a plan and at least one target in the approved state.
            byte[] projection = ReviewProjection.approved(document, facts, files, locale, generation);
            phase = "approved";
            discardCandidate(false);
            return projection;
        } catch (Exception failure) {
            String message = failure.getMessage() == null ? "" : failure.getMessage();
            int status = httpStatus(message);
            if (status == 409 || terminalStatus(status)) {
                clearPending();
                phase = "refused";
                String why = status == 409 ? "changed_plan" : "approval_refused";
                return ReviewProjection.refused(locale, why);
            }
            phase = "pending_retry";
            if (document != null && facts != null && files != null) {
                return ReviewProjection.pendingRetry(document, facts, files, locale);
            }
            return ReviewProjection.failure(locale, "unavailable");
        }
    }

    private CandidateClient client() throws Exception {
        return new CandidateClient(maintenanceOrigin, token, maintenanceCa, route.get());
    }

    /** Re-read the installed authority so a changed store/origin/CA invalidates the candidate. */
    private Map<String, Object> currentAuthority() throws Exception {
        if (authorityFile == null || !authorityFile.isFile()) refuse("review_authority_missing");
        byte[] payload = Files.readAllBytes(authorityFile.toPath());
        if (payload.length == 0 || payload.length > 65536) refuse("review_authority_limit");
        Map<String, Object> current = json(payload, 65536);
        String expected = LocalView.digest(PublisherAuthority.canonical(authority));
        String actual = LocalView.digest(PublisherAuthority.canonical(current));
        need(expected.equals(actual));
        need(maintenanceOrigin.equals(state.maintenanceOrigin()));
        need(maintenanceCa.equals(state.maintenanceCa()));
        return current;
    }

    private void verifyPageAuthority(Map<String, Object> plan, Map<String, Object> current)
            throws Exception {
        PublisherAuthority.Permission permission = verifyBundle(current, state.policyFloor());
        need(str(plan, "group_id").equals(str(current, "group_id"))
                && str(plan, "origin").equals(str(current, "origin"))
                && str(plan, "user_id").equals(str(permission.grant(), "user_id"))
                && str(plan, "device_id").equals(PublisherAuthority.keyId(key.publicKey()))
                && num(plan, "policy_version") == policyVersion);
        need(PageReleaseProtocol.scopeAllows(permission.grant(), plan));
    }

    private PublisherAuthority.Permission verifyBundle(Map<String, Object> value, long floor)
            throws Exception {
        keys(value, "root_spki", "root_sha256", "policy", "chain", "group_id", "origin");
        java.security.PublicKey root = PublisherAuthority.publicKey(str(value, "root_spki"));
        need(LocalView.digest(root.getEncoded()).equals(str(value, "root_sha256")));
        Map<String, Object> policy = PublisherAuthority.policy(obj(value, "policy"), root,
                str(value, "group_id"), str(value, "origin"), now(), floor);
        PublisherAuthority.Permission permission = PublisherAuthority.permission(
                array(value.get("chain")), root, policy, now());
        need(PublisherAuthority.keyId(permission.key())
                .equals(PublisherAuthority.keyId(key.publicKey())));
        return permission;
    }

    private void discardCandidate(boolean clearPending) {
        document = null;
        files = null;
        facts = null;
        token = null;
        expires = 0;
        planId = "";
        revision = "";
        if (clearPending) clearPending();
    }

    private void clearPending() {
        try {
            state.clearPending();
        } catch (Exception ignored) {
            // A stale/absent pending record cannot widen signing authority.
        }
    }

    static int generation(Map<String, Object> accepted) {
        Object value = accepted == null ? null : accepted.get("distribution");
        if (value instanceof Map) value = ((Map<?, ?>) value).get("generation");
        if (value == null && accepted != null) value = accepted.get("generation");
        if (value instanceof Number) return Math.max(0, ((Number) value).intValue());
        if (value instanceof org.kiosk.harness.delivery.DeliveryJson.NumberToken) {
            try {
                return Math.max(0, Integer.parseInt(
                        ((org.kiosk.harness.delivery.DeliveryJson.NumberToken) value).token()));
            } catch (RuntimeException malformed) {
                return 0;
            }
        }
        return 0;
    }

    private static boolean pagePending(Map<String, Object> pending) {
        try {
            Map<String, Object> outer = object(parse(
                    b64(str(obj(pending, "approval"), "payload"), 32768), 32768));
            return "page-publication".equals(str(outer, "kind"));
        } catch (Exception malformed) {
            return false;
        }
    }

    private static String reason(Exception failure) {
        String message = failure == null || failure.getMessage() == null
                ? "" : failure.getMessage();
        if (message.contains("expired")) return "expired";
        if (message.contains("token") || message.contains("ticket")
                || message.contains("origin") || message.contains("session")) {
            return "changed_session";
        }
        if (message.contains("authority") || message.contains("policy")
                || message.contains("grant") || message.contains("scope")
                || message.contains("device")) {
            return "changed_authority";
        }
        if (message.contains("package") || message.contains("artifact")
                || message.contains("content") || message.contains("manifest")) {
            return "changed_package";
        }
        if (message.contains("plan") || message.contains("document")
                || message.contains("renderer") || message.contains("revision")) {
            return "changed_plan";
        }
        if ("TYPE_REFUSED".equals(message) || "STRUCTURE_REFUSED".equals(message)
                || "JSON_SYNTAX".equals(message) || "JSON_BOUND".equals(message)
                || "DUPLICATE_JSON_FIELD".equals(message) || "UNICODE_REFUSED".equals(message)) {
            return "changed_plan";
        }
        return "unavailable";
    }

    private static boolean terminalStatus(int status) {
        return status == 400 || status == 401 || status == 403 || status == 404
                || status == 410 || status == 422;
    }

    private static int httpStatus(String message) {
        int at = message == null ? -1 : message.indexOf("publisher_http_");
        if (at < 0) return 0;
        int start = at + "publisher_http_".length();
        int end = start;
        while (end < message.length() && Character.isDigit(message.charAt(end))) end++;
        try {
            return Integer.parseInt(message.substring(start, end));
        } catch (Exception malformed) {
            return 0;
        }
    }

    private static long now() {
        return System.currentTimeMillis() / 1000L;
    }
}
