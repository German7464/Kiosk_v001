package org.kiosk.harness.publishing;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.delivery.PageReleaseProtocol;
import static org.kiosk.harness.delivery.DeliveryJson.*;
import static org.kiosk.harness.delivery.DeliveryProtocol.*;

/**
 * Native-only canonical projection for the bundled local review page. Only
 * independently verified facts are copied; unknown plan/target values, server
 * text and secrets never enter it. A state that cannot supply complete bounded
 * facts is a terminal refusal and can never be confirmed.
 */
public final class ReviewProjection {
    public static final int MAX_TARGETS = 100, MAX_PARENTS = 32, MAX_ROWS = 512;
    public static final int MAX_OBJECTS = 2048, MAX_TOTAL = 2 * 1024 * 1024;
    public static final Set<String> STATES = Set.of(
            "review", "submitting", "pending_retry", "approved", "refused", "expired", "cancelled");
    public static final Set<String> REASONS = Set.of(
            "cancelled", "expired", "changed_plan", "changed_session", "changed_authority",
            "changed_package", "approval_refused", "unavailable");
    private static final Set<String> KINDS = Set.of(
            "event", "dataset", "block", "layout", "page", "profile", "assignment");
    private static final Set<String> EXCLUSION_REASONS = Set.of(
            "unready", "unselected", "invalid", "dependency");
    private static final String IDENTIFIER = "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$";

    private ReviewProjection() {}

    public static byte[] review(Map<String, Object> document, Map<String, Object> facts,
            Map<String, PageReleaseProtocol.Files> files, String locale) throws Exception {
        return full("review", document, facts, files, locale);
    }

    public static byte[] submitting(Map<String, Object> document, Map<String, Object> facts,
            Map<String, PageReleaseProtocol.Files> files, String locale) throws Exception {
        return full("submitting", document, facts, files, locale);
    }

    public static byte[] pendingRetry(Map<String, Object> document, Map<String, Object> facts,
            Map<String, PageReleaseProtocol.Files> files, String locale) throws Exception {
        return full("pending_retry", document, facts, files, locale);
    }

    public static byte[] approved(Map<String, Object> document, Map<String, Object> facts,
            Map<String, PageReleaseProtocol.Files> files, String locale, long generation)
            throws Exception {
        if (generation < 0 || generation > 1000000000L) refuse("review_projection_unavailable");
        Map<String, Object> projection = projection("approved", document, facts, files, locale);
        int targetCount = array(projection.get("targets")).size();
        if (targetCount < 1 || targetCount > MAX_TARGETS) refuse("review_projection_unavailable");
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("state", "approved");
        result.put("generation", generation);
        result.put("target_count", (long) targetCount);
        projection.put("result", result);
        return bytes(projection);
    }

    public static byte[] refused(String locale, String reason) throws Exception {
        return terminal("refused", locale, refusedResult(reason));
    }

    public static byte[] cancelled(String locale) throws Exception {
        return terminal("cancelled", locale, refusedResult("cancelled"));
    }

    public static byte[] expired(String locale) throws Exception {
        return terminal("expired", locale, refusedResult("expired"));
    }

    public static byte[] failure(String locale, String reason) throws Exception {
        if ("expired".equals(reason)) return expired(locale);
        if ("cancelled".equals(reason)) return cancelled(locale);
        return refused(locale, reason);
    }

    private static byte[] full(String state, Map<String, Object> document,
            Map<String, Object> facts, Map<String, PageReleaseProtocol.Files> files,
            String locale) throws Exception {
        return bytes(projection(state, document, facts, files, locale));
    }

    private static Map<String, Object> projection(String state, Map<String, Object> document,
            Map<String, Object> facts, Map<String, PageReleaseProtocol.Files> files,
            String locale) throws Exception {
        locale(locale);
        if (!"review".equals(state) && !"submitting".equals(state) && !"pending_retry".equals(state)
                && !"approved".equals(state)) {
            refuse("review_projection_unavailable");
        }
        Map<String, Object> projection = empty(state, locale);
        projection.put("plan", plan(document, facts));
        projection.put("targets", targets(facts, files));
        projection.put("included", rows(facts, "included", false));
        projection.put("excluded", rows(facts, "excluded", true));
        projection.put("package_files", inventory(files));
        projection.put("counts", counts(projection));
        projection.put("result", null);
        return projection;
    }

    private static byte[] terminal(String state, String locale, Map<String, Object> result)
            throws Exception {
        locale(locale);
        Map<String, Object> projection = empty(state, locale);
        projection.put("result", result);
        return bytes(projection);
    }

    private static Map<String, Object> refusedResult(String reason) throws Exception {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("state", "refused");
        result.put("reason", reason(reason));
        return result;
    }

    private static Map<String, Object> empty(String state, String locale) {
        Map<String, Object> projection = new LinkedHashMap<>();
        projection.put("version", 1L);
        projection.put("state", state);
        projection.put("locale", locale);
        projection.put("plan", null);
        projection.put("targets", new ArrayList<>());
        projection.put("included", new ArrayList<>());
        projection.put("excluded", new ArrayList<>());
        projection.put("package_files", new ArrayList<>());
        Map<String, Object> counts = new LinkedHashMap<>();
        counts.put("targets", 0L);
        counts.put("included", 0L);
        counts.put("excluded", 0L);
        counts.put("package_files", 0L);
        counts.put("settings_version", 0L);
        projection.put("counts", counts);
        projection.put("result", null);
        return projection;
    }

    private static Map<String, Object> counts(Map<String, Object> projection) throws Exception {
        Map<String, Object> counts = new LinkedHashMap<>();
        counts.put("targets", (long) array(projection.get("targets")).size());
        counts.put("included", (long) array(projection.get("included")).size());
        counts.put("excluded", (long) array(projection.get("excluded")).size());
        counts.put("package_files", (long) array(projection.get("package_files")).size());
        counts.put("settings_version", 0L);
        return counts;
    }

    private static Map<String, Object> plan(Map<String, Object> document,
            Map<String, Object> facts) throws Exception {
        Map<String, Object> signed = obj(document, "plan");
        String id = hash(str(facts, "plan_id"));
        String userId = identifier(str(facts, "user_id"));
        long policyVersion = bounded(number(facts.get("policy_version")), 1, 1000000);
        long expires = bounded(number(facts.get("expires")), 0, 99999999999L);
        String revision = hash(str(facts, "revision_sha256"));
        String dependencies = hash(str(signed, "dependencies_sha256"));
        List<Object> parents = array(signed.get("parents"));
        if (parents.size() > MAX_PARENTS) refuse("review_projection_unavailable");
        List<Object> parentHashes = new ArrayList<>();
        for (Object item : parents) parentHashes.add(hash(string(item)));
        String build = null, js = null, css = null;
        for (Object item : array(facts.get("targets"))) {
            Map<String, Object> row = object(item);
            String nextBuild = text(str(row, "renderer"), 128);
            String nextJs = hash(str(row, "renderer_js_sha256"));
            String nextCss = hash(str(row, "renderer_css_sha256"));
            if (build == null) {
                build = nextBuild;
                js = nextJs;
                css = nextCss;
            } else if (!build.equals(nextBuild) || !js.equals(nextJs) || !css.equals(nextCss)) {
                refuse("review_projection_unavailable");
            }
        }
        if (build == null) refuse("review_projection_unavailable");
        Map<String, Object> renderer = new LinkedHashMap<>();
        renderer.put("build_id", build);
        renderer.put("js_sha256", js);
        renderer.put("css_sha256", css);
        Map<String, Object> plan = new LinkedHashMap<>();
        plan.put("id", id);
        plan.put("confirmation", id.substring(0, 8).toUpperCase(Locale.ROOT));
        plan.put("user_id", userId);
        plan.put("device_id", hash(str(facts, "publisher_device_id")));
        plan.put("policy_version", policyVersion);
        plan.put("expires", expires);
        plan.put("revision_sha256", revision);
        plan.put("dependencies_sha256", dependencies);
        plan.put("renderer", renderer);
        plan.put("parents", parentHashes);
        return plan;
    }

    private static List<Object> targets(Map<String, Object> facts,
            Map<String, PageReleaseProtocol.Files> files) throws Exception {
        List<Object> rows = array(facts.get("targets"));
        if (rows.size() < 1 || rows.size() > MAX_TARGETS) refuse("review_projection_unavailable");
        String revision = hash(str(facts, "revision_sha256"));
        Set<String> devices = new HashSet<>();
        List<Object> result = new ArrayList<>();
        for (Object item : rows) {
            Map<String, Object> row = object(item);
            String device = identifier(str(row, "device_id"));
            if (!devices.add(device)) refuse("review_projection_unavailable");
            PageReleaseProtocol.Files packageFiles = files.get(device);
            if (packageFiles == null || packageFiles.packageFiles().isEmpty()) {
                refuse("review_projection_unavailable");
            }
            Map<String, Object> target = new LinkedHashMap<>();
            target.put("device_id", device);
            target.put("projection", text(str(row, "projection"), 64));
            target.put("destination", text(str(row, "destination"), 256));
            target.put("profile_id", optionalIdentifier(row.get("profile_id")));
            target.put("profile_version", bounded(optionalLong(row.get("profile_version")), 0, 1000000));
            target.put("mode", optionalText(row.get("mode"), 64));
            target.put("configuration_sha256", optionalHash(row.get("configuration_sha256")));
            target.put("page_target", identifier(str(row, "projection")));
            target.put("start_page", optionalText(row.get("start_page"), 128));
            target.put("page_count", bounded(optionalLong(row.get("page_count")), 0, 100000));
            target.put("block_count", bounded(optionalLong(row.get("block_count")), 0, 100000));
            target.put("dataset_count", bounded(optionalLong(row.get("dataset_count")), 0, 100000));
            target.put("event_count", bounded(optionalLong(row.get("event_count")), 0, 1000000));
            target.put("revision_sha256", revision);
            target.put("content_sha256", hash(str(row, "content_sha256")));
            target.put("metadata_sha256", hash(str(row, "metadata_sha256")));
            target.put("package_id", hash(str(row, "package_id")));
            target.put("raw_manifest_sha256", hash(str(row, "raw_manifest_sha256")));
            target.put("file_count", (long) packageFiles.packageFiles().size());
            result.add(target);
        }
        return result;
    }

    private static List<Object> rows(Map<String, Object> facts, String key, boolean excluded)
            throws Exception {
        List<Object> rows = array(facts.get(key));
        if (rows.size() > MAX_OBJECTS) refuse("review_projection_unavailable");
        List<Object> result = new ArrayList<>();
        for (Object item : rows) {
            Map<String, Object> row = object(item);
            String identity = text(str(row, "id"), 128);
            Map<String, Object> value = new LinkedHashMap<>();
            value.put("kind", kind(identity));
            value.put("id", identity);
            value.put("version", bounded(number(row.get("version")), 0, 1000000));
            value.put("author", text(str(row, "author"), 256));
            if (excluded) {
                value.put("reason", exclusionReason(optionalString(row.get("reason"))));
            }
            result.add(value);
        }
        return result;
    }

    private static List<Object> inventory(Map<String, PageReleaseProtocol.Files> files)
            throws Exception {
        List<Object> result = new ArrayList<>();
        for (Map.Entry<String, PageReleaseProtocol.Files> target : new TreeMap<>(files).entrySet()) {
            String device = identifier(target.getKey());
            Map<String, byte[]> packageFiles = target.getValue().packageFiles();
            List<String> paths = new ArrayList<>(packageFiles.keySet());
            paths.sort(Comparator.comparing((String path) -> !path.equals("manifest.json"))
                    .thenComparing(Comparator.naturalOrder()));
            for (String path : paths) {
                if (result.size() >= MAX_ROWS) refuse("review_projection_unavailable");
                byte[] value = packageFiles.get(path);
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("device_id", device);
                row.put("path", safePath(path));
                row.put("size", (long) value.length);
                row.put("sha256", LocalView.digest(value));
                result.add(row);
            }
        }
        return result;
    }

    private static String kind(String identity) throws IOException {
        if (identity.matches("[1-9][0-9]{0,9}")) return "event";
        for (String kind : KINDS) {
            if (identity.startsWith(kind + "-") && identity.length() == kind.length() + 33) {
                if (identity.substring(kind.length() + 1).matches("[0-9a-f]{32}")) return kind;
            }
        }
        refuse("review_projection_unavailable");
        return null;
    }

    private static String exclusionReason(String value) {
        if (value == null || value.isEmpty()) return "invalid";
        if (EXCLUSION_REASONS.contains(value)) return value;
        switch (value) {
            case "working":
                return "unready";
            case "target_out_of_scope":
                return "unselected";
            case "dependency_not_in_plan":
            case "published_dependant_pinned":
                return "dependency";
            default:
                return "invalid";
        }
    }

    private static String safePath(String value) throws IOException {
        String path = text(value, 256);
        if (path.startsWith("/") || path.indexOf('\\') >= 0) refuse("review_projection_unavailable");
        for (String segment : path.split("/", -1)) {
            if ("..".equals(segment)) refuse("review_projection_unavailable");
        }
        return path;
    }

    private static byte[] bytes(Map<String, Object> projection) throws Exception {
        byte[] value = PublisherAuthority.canonical(projection);
        if (value.length > MAX_TOTAL) refuse("review_projection_unavailable");
        return value;
    }

    private static void locale(String value) throws IOException {
        if (!"en".equals(value) && !"ru".equals(value)) refuse("review_locale");
    }

    private static String reason(String value) throws IOException {
        if (!REASONS.contains(value)) refuse("review_reason");
        return value;
    }

    private static long bounded(long value, long minimum, long maximum) throws IOException {
        if (value < minimum || value > maximum) refuse("review_projection_unavailable");
        return value;
    }

    private static long optionalLong(Object value) throws Exception {
        return value == null ? 0L : number(value);
    }

    private static long number(Object value) throws Exception {
        if (value instanceof org.kiosk.harness.delivery.DeliveryJson.NumberToken) return integer(value);
        if (value instanceof Long || value instanceof Integer) return ((Number) value).longValue();
        refuse("review_projection_unavailable");
        return 0L;
    }

    private static String optionalString(Object value) throws Exception {
        return value == null ? null : string(value);
    }

    private static String identifier(String value) throws IOException {
        if (value == null || !value.matches(IDENTIFIER)) refuse("review_projection_unavailable");
        return value;
    }

    private static String optionalIdentifier(Object value) throws Exception {
        return value == null ? null : identifier(string(value));
    }

    private static String optionalText(Object value, int maximum) throws Exception {
        return value == null ? null : text(string(value), maximum);
    }

    private static String optionalHash(Object value) throws Exception {
        return value == null ? null : hash(string(value));
    }

    private static String text(String value, int maximum) throws IOException {
        if (value == null || value.isEmpty() || value.length() > maximum) {
            refuse("review_projection_unavailable");
        }
        for (int index = 0; index < value.length(); index++) {
            char character = value.charAt(index);
            if (character < 0x20 || character == 0x7f) refuse("review_projection_unavailable");
        }
        return value;
    }
}
