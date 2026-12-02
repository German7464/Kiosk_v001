package org.kiosk.harness.delivery;

import static org.junit.Assert.*;

import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

public final class DiagnosticQueueTest {
    private static final String SESSION = "12345678-1234-1234-1234-123456789012";
    private static final long NOW = 2_000_000_000;
    @Rule public final TemporaryFolder directory = new TemporaryFolder();

    private JSONObject event(long time, int sequence) throws Exception {
        return DeliveryDiagnostics.project(DeliveryDiagnostics.Event.TLS_REFUSED,
                DeliveryDiagnostics.Reason.DISPLAY, time, SESSION, sequence, "11");
    }

    @Test public void queueSurvivesReopenIsBoundedAndNeverCrossesEnrollment() throws Exception {
        var path = directory.getRoot().toPath();
        var queue = new DiagnosticQueue(path);
        for (int i = 0; i <= DiagnosticQueue.CAPACITY; i++) queue.add("scope-a", event(NOW, i), 0, NOW);
        var reopened = new DiagnosticQueue(path);
        assertEquals(0, reopened.batch("scope-b", NOW).length());
        var batch = reopened.batch("scope-a", NOW);
        assertEquals(DiagnosticQueue.BATCH_SIZE, batch.length());
        assertEquals(1, batch.getJSONObject(0).getInt("seq"));
        reopened.add("scope-b", event(NOW, 0), 0, NOW);
        assertEquals(0, reopened.batch("scope-a", NOW).length());
        assertEquals(1, reopened.batch("scope-b", NOW).length());
        assertEquals(0, reopened.batch("scope-b", NOW + 8L * 24 * 60 * 60).length());
    }

    @Test public void acknowledgesOnlyExactSentIdsAndRemembersHistoricalExits() throws Exception {
        var queue = new DiagnosticQueue(directory.getRoot().toPath());
        var first = event(NOW, 0);
        var second = event(NOW, 1);
        queue.add("scope", first, 123, NOW);
        queue.add("scope", second, 0, NOW);
        var batch = queue.batch("scope", NOW);
        queue.acknowledge("scope", batch, new JSONObject().put("accepted", new JSONArray().put("unknown")), NOW);
        assertEquals(2, queue.batch("scope", NOW).length());
        queue.acknowledge("scope", batch, new JSONObject().put("accepted", new JSONArray().put(first.getString("id"))), NOW);
        queue.add("scope", event(NOW, 2), 123, NOW);
        var remaining = queue.batch("scope", NOW);
        assertEquals(1, remaining.length());
        assertEquals(second.getString("id"), remaining.getJSONObject(0).getString("id"));
    }

    @Test public void ordinaryEventsDoNotEvictAQueuedFailure() throws Exception {
        var queue = new DiagnosticQueue(directory.getRoot().toPath());
        var failure = event(NOW, 0);
        queue.add("scope", failure, 0, NOW);
        for (int i = 1; i <= DiagnosticQueue.CAPACITY; i++) {
            var start = DeliveryDiagnostics.project(DeliveryDiagnostics.Event.PROCESS_START,
                    DeliveryDiagnostics.Reason.DISPLAY, NOW, SESSION, i, "11");
            queue.add("scope", start, 0, NOW);
        }
        var retained = queue.batch("scope", NOW);
        assertEquals(failure.getString("id"), retained.getJSONObject(0).getString("id"));
        assertEquals(2, retained.getJSONObject(1).getInt("seq"));
    }

    @Test public void eventProjectionRefusesRawFieldsAndVersionOrReasonSubstitution() throws Exception {
        var projected = event(NOW, 0);
        var fields = new java.util.HashSet<String>();
        projected.keys().forEachRemaining(fields::add);
        assertEquals(Set.of("id", "occurred_at", "session_id", "seq", "component", "code", "level", "version", "reason"),
                fields);
        assertTrue(DeliveryDiagnostics.safeEvent(projected));
        assertFalse(DeliveryDiagnostics.safeEvent(event(NOW, 0).put("url", "https://example.invalid")));
        assertFalse(DeliveryDiagnostics.safeEvent(event(NOW, 0).put("reason", "fake-token")));
        assertFalse(DeliveryDiagnostics.safeEvent(event(NOW, 0).put("version", 11)));
        assertFalse(DeliveryDiagnostics.safeEvent(event(NOW, 0).put("code", "stack_trace")));
    }

    @Test public void capabilityBindingChangesWithServerDeviceOrReenrollment() throws Exception {
        var anchor = new DeliveryProtocol.Bootstrap("initial", "group", "server", "https://site.invalid:443",
                "public-ca", "group-key", null, 0, NOW);
        var state = new JSONObject().put("device", "device-a").put("request", "request-a")
                .put("credential", "credential-a").put("secret", "secret-a");
        String scope = DeliveryDiagnostics.binding(anchor, state);
        assertTrue(scope.matches("[a-f0-9]{64}"));
        assertNotEquals(scope, DeliveryDiagnostics.binding(anchor, state.put("device", "device-b")));
        state.put("device", "device-a");
        state.put("credential", "renewed-credential").put("secret", "renewed-secret");
        assertEquals(scope, DeliveryDiagnostics.binding(anchor, state));
        assertNotEquals(scope, DeliveryDiagnostics.binding(anchor, state.put("request", "request-b")));
        state.remove("credential");
        assertNull(DeliveryDiagnostics.binding(anchor, state));
    }
}
