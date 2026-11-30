package org.kiosk.harness.publishing;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.junit.Test;
import org.kiosk.harness.delivery.DeliveryJson.NumberToken;
import org.kiosk.harness.delivery.PageReleaseProtocol;
import static org.junit.Assert.*;
import static org.kiosk.harness.delivery.DeliveryJson.*;
import static org.kiosk.harness.delivery.DeliveryProtocol.*;

public class ReviewProjectionTest {
    private static final String PLAN = "1".repeat(64), REVISION = "2".repeat(64);
    private static final String PUBLISHER = "3".repeat(64), CONFIG = "4".repeat(64);
    private static final String METADATA = "5".repeat(64), CONTENT = "6".repeat(64);
    private static final String RENDERER = "7".repeat(64), JS = "8".repeat(64);
    private static final String CSS = "9".repeat(64), PACKAGE = "a".repeat(64);
    private static final String RAW = "b".repeat(64), DEPENDENCIES = "c".repeat(64);
    private static final String PARENT = "d".repeat(64);
    private static final String PAGE = "page-" + "1".repeat(32);
    private static final String BLOCK = "block-" + "2".repeat(32);

    private static NumberToken n(long value) { return new NumberToken(Long.toString(value)); }

    private static List<Object> a(Object... values) {
        List<Object> list = new ArrayList<>();
        for (Object value : values) list.add(value);
        return list;
    }

    private static Map<String, Object> m(Object... pairs) {
        Map<String, Object> map = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) map.put((String) pairs[i], pairs[i + 1]);
        return map;
    }

    private static Map<String, Object> document() {
        return m("plan", m("dependencies_sha256", DEPENDENCIES, "parents", a(PARENT)));
    }

    private static Map<String, Object> facts() {
        Map<String, Object> target = m(
                "device_id", "display1", "projection", "kiosk-landscape",
                "destination", "android-pages-v1", "profile_id", "kiosk-profile",
                "profile_version", n(1), "mode", "kiosk", "configuration_sha256", CONFIG,
                "metadata_sha256", METADATA, "content_sha256", CONTENT, "renderer", RENDERER,
                "renderer_js_sha256", JS, "renderer_css_sha256", CSS, "package_id", PACKAGE,
                "raw_manifest_sha256", RAW);
        return m("plan_id", PLAN, "revision_sha256", REVISION,
                "publisher_device_id", PUBLISHER, "user_id", "alice",
                "policy_version", n(1), "expires", n(2000), "parents", a(PARENT),
                "included", a(m("id", PAGE, "version", n(1), "author", "alice")),
                "excluded", a(m("id", BLOCK, "version", n(2), "author", "alice", "reason", "working")),
                "targets", a(target));
    }

    private static Map<String, PageReleaseProtocol.Files> files(Map<String, byte[]> packageFiles) {
        return Map.of("display1", PageReleaseProtocol.Files.packageOnly(packageFiles));
    }

    private static Map<String, Object> parseProjection(byte[] value) throws Exception {
        return object(parse(value, ReviewProjection.MAX_TOTAL));
    }

    @Test public void buildsAllowlistedCanonicalReviewProjection() throws Exception {
        Map<String, byte[]> packageFiles = new LinkedHashMap<>();
        packageFiles.put("data/page-release.json", "{}".getBytes(StandardCharsets.UTF_8));
        packageFiles.put("images/card.png", "png".getBytes(StandardCharsets.UTF_8));
        packageFiles.put("manifest.json", "{}".getBytes(StandardCharsets.UTF_8));
        byte[] first = ReviewProjection.review(document(), facts(), files(packageFiles), "en");
        byte[] second = ReviewProjection.review(document(), facts(), files(packageFiles), "en");
        assertArrayEquals(first, second);
        Map<String, Object> projection = parseProjection(first);
        assertEquals(Set.of("version", "state", "locale", "plan", "targets", "included",
                "excluded", "package_files", "counts", "result"), projection.keySet());
        assertEquals("review", str(projection, "state"));
        assertEquals("en", str(projection, "locale"));
        assertEquals(1, num(projection, "version"));
        Map<String, Object> plan = obj(projection, "plan");
        assertEquals(PLAN, str(plan, "id"));
        assertEquals(PLAN.substring(0, 8).toUpperCase(), str(plan, "confirmation"));
        assertEquals(DEPENDENCIES, str(plan, "dependencies_sha256"));
        assertEquals(RENDERER, str(obj(plan, "renderer"), "build_id"));
        assertEquals(1, array(projection.get("targets")).size());
        List<Object> inventory = array(projection.get("package_files"));
        assertEquals(3, inventory.size());
        assertEquals("manifest.json", str(object(inventory.get(0)), "path"));
        assertEquals("data/page-release.json", str(object(inventory.get(1)), "path"));
        assertEquals("images/card.png", str(object(inventory.get(2)), "path"));
        assertEquals(3, num(obj(projection, "counts"), "package_files"));
        assertNull(projection.get("result"));
        assertEquals("page", str(object(array(projection.get("included")).get(0)), "kind"));
        assertEquals("block", str(object(array(projection.get("excluded")).get(0)), "kind"));
        assertEquals("unready", str(object(array(projection.get("excluded")).get(0)), "reason"));
        String text = new String(first, StandardCharsets.UTF_8);
        assertFalse(text.toLowerCase().contains("token"));
        assertFalse(text.contains("Bearer"));
    }

    @Test public void acceptsTextRendererBuildId() throws Exception {
        Map<String, Object> facts = new LinkedHashMap<>(facts());
        Map<String, Object> target = object(array(facts.get("targets")).get(0));
        target.put("renderer", "renderer-build-1");
        byte[] value = ReviewProjection.review(document(), facts,
                files(Map.of("data/page-release.json", new byte[] {1})), "en");
        Map<String, Object> projection = parseProjection(value);
        assertEquals("renderer-build-1",
                str(obj(obj(projection, "plan"), "renderer"), "build_id"));
    }

    @Test public void sanitizedOutcomesCarryNoSignatureOrServerText() throws Exception {
        Map<String, Object> approved = parseProjection(ReviewProjection.approved(
                document(), facts(), files(Map.of("data/page-release.json", new byte[] {1})), "ru", 7));
        assertEquals("approved", str(approved, "state"));
        assertNotNull(approved.get("plan"));
        assertEquals(PLAN, str(obj(approved, "plan"), "id"));
        assertEquals(1, array(approved.get("targets")).size());
        Map<String, Object> result = obj(approved, "result");
        assertEquals("approved", str(result, "state"));
        assertEquals(7, num(result, "generation"));
        assertEquals(1, num(result, "target_count"));
        assertFalse(result.containsKey("package_id"));

        Map<String, Object> refused = parseProjection(ReviewProjection.refused("en", "changed_plan"));
        assertEquals("refused", str(refused, "state"));
        assertNull(refused.get("plan"));
        assertEquals(0, array(refused.get("targets")).size());
        assertEquals(0, array(refused.get("included")).size());
        assertEquals(0, array(refused.get("excluded")).size());
        assertEquals(0, array(refused.get("package_files")).size());
        assertEquals("refused", str(obj(refused, "result"), "state"));
        assertEquals("changed_plan", str(obj(refused, "result"), "reason"));

        Map<String, Object> cancelled = parseProjection(ReviewProjection.cancelled("en"));
        assertEquals("cancelled", str(cancelled, "state"));
        assertEquals("refused", str(obj(cancelled, "result"), "state"));
        assertEquals("cancelled", str(obj(cancelled, "result"), "reason"));

        Map<String, Object> expired = parseProjection(ReviewProjection.expired("en"));
        assertEquals("expired", str(expired, "state"));
        assertEquals("refused", str(obj(expired, "result"), "state"));
        assertEquals("expired", str(obj(expired, "result"), "reason"));
    }

    @Test public void submittingAndPendingRetryKeepExactFacts() throws Exception {
        Map<String, byte[]> packageFiles = Map.of("data/page-release.json", new byte[] {1});
        Map<String, Object> submitting = parseProjection(ReviewProjection.submitting(
                document(), facts(), files(packageFiles), "en"));
        assertEquals("submitting", str(submitting, "state"));
        assertNotNull(submitting.get("plan"));
        assertEquals(1, array(submitting.get("targets")).size());
        assertNull(submitting.get("result"));
        Map<String, Object> pending = parseProjection(ReviewProjection.pendingRetry(
                document(), facts(), files(packageFiles), "en"));
        assertEquals("pending_retry", str(pending, "state"));
        assertNotNull(pending.get("plan"));
        assertEquals(1, array(pending.get("targets")).size());
        assertNull(pending.get("result"));
    }

    @Test public void mapsServerExclusionReasonsToTheClosedProjectionEnum() throws Exception {
        Map<String, byte[]> packageFiles = Map.of("data/page-release.json", new byte[] {1});
        String[][] cases = {
                {"working", "unready"},
                {"target_out_of_scope", "unselected"},
                {"dependency_not_in_plan", "dependency"},
                {"published_dependant_pinned", "dependency"},
                {"events_module_unavailable", "invalid"},
                {"unexpected draft text", "invalid"}
        };
        for (String[] item : cases) {
            Map<String, Object> facts = new LinkedHashMap<>(facts());
            facts.put("excluded", a(m("id", BLOCK, "version", n(2), "author", "alice",
                    "reason", item[0])));
            Map<String, Object> projection = parseProjection(ReviewProjection.review(
                    document(), facts, files(packageFiles), "en"));
            assertEquals(item[1], str(object(array(projection.get("excluded")).get(0)), "reason"));
        }
    }

    @Test public void readsApprovedGenerationFromDistribution() throws Exception {
        assertEquals(2, MaintenancePageReview.generation(
                m("version", n(1), "state", "approved",
                  "distribution", m("state", "ready", "generation", n(2)))));
        assertEquals(3, MaintenancePageReview.generation(m("generation", n(3))));
        assertEquals(0, MaintenancePageReview.generation(m("state", "approved")));
    }

    @Test public void representsEventObjectsInIncludedRows() throws Exception {
        Map<String, Object> facts = new LinkedHashMap<>(facts());
        facts.put("included", a(m("id", "1", "version", n(1), "author", "alice")));
        Map<String, Object> projection = parseProjection(ReviewProjection.review(
                document(), facts, files(Map.of("data/page-release.json", new byte[] {1})), "en"));
        assertEquals("event",
                str(object(array(projection.get("included")).get(0)), "kind"));
    }

    @Test public void refusesUnrepresentableKindAndOversizedInventory() throws Exception {
        Map<String, Object> eventFacts = new LinkedHashMap<>(facts());
        eventFacts.put("included", a(m("id", "0", "version", n(1), "author", "alice")));
        IOException kind = assertThrows(IOException.class, () -> ReviewProjection.review(
                document(), eventFacts, files(Map.of("data/page-release.json", new byte[] {1})), "en"));
        assertEquals("review_projection_unavailable", kind.getMessage());

        Map<String, byte[]> packageFiles = new LinkedHashMap<>();
        for (int i = 0; i < 513; i++) {
            packageFiles.put("data/file-" + i, new byte[] {(byte) i});
        }
        assertThrows(IOException.class,
                () -> ReviewProjection.review(document(), facts(), files(packageFiles), "en"));
        assertThrows(IOException.class,
                () -> ReviewProjection.review(document(), facts(),
                        Map.of("display1", PageReleaseProtocol.Files.packageOnly(Map.of())), "en"));
        assertThrows(IOException.class,
                () -> ReviewProjection.review(document(), facts(), files(Map.of()), "fr"));
    }
}
