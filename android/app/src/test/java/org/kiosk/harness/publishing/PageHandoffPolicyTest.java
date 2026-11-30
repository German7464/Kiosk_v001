package org.kiosk.harness.publishing;

import java.io.IOException;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import org.junit.Test;
import static org.junit.Assert.*;

public class PageHandoffPolicyTest {
    private static final String TOKEN = "0123456789abcdef".repeat(4);
    private static final String CONTENT = "https://content.example:443";
    private static final String MAINTENANCE = "https://maintenance.example:8443";
    private static final String PAGE = MAINTENANCE + "/?kiosk_app=publication-v1";

    private static String encoded(String value) throws Exception {
        return URLEncoder.encode(value, StandardCharsets.UTF_8.name());
    }

    private static String handoff(String version, String expires, String content,
            String maintenance) throws Exception {
        return "kiosk://roaming/page#version=" + encoded(version)
                + "&token=" + TOKEN
                + "&expires=" + encoded(expires)
                + "&content_origin=" + encoded(content)
                + "&maintenance_origin=" + encoded(maintenance);
    }

    private static PageHandoffPolicy.Accepted accept(String page, boolean topFrame,
            boolean gesture, String handoff) throws IOException {
        return PageHandoffPolicy.accept(page, topFrame, gesture, handoff, CONTENT, MAINTENANCE, 1000);
    }

    private static PageHandoffPolicy.Accepted acceptEditor(String page, boolean topFrame,
            boolean gesture, String handoff) throws IOException {
        return PageHandoffPolicy.acceptEditor(page, topFrame, gesture, handoff,
                CONTENT, MAINTENANCE, 1000);
    }

    @Test public void acceptsExactTopFrameGestureHandoffOnlyFromMarkedRoot() throws Exception {
        String link = handoff("1", "2000", CONTENT, MAINTENANCE);
        PageHandoffPolicy.Accepted marked = accept(
                PAGE, true, true, link);
        assertEquals(link, marked.uri());
        assertEquals(2000, marked.expires());
        assertEquals(CONTENT, marked.contentOrigin());
        assertEquals(MAINTENANCE, marked.maintenanceOrigin());
        assertEquals("native_page_web_path",
                refused(() -> accept(MAINTENANCE + "/", true, true, link)));
    }

    @Test public void refusesSubframeNoGestureAndForeignCurrentPages() throws Exception {
        String link = handoff("1", "2000", CONTENT, MAINTENANCE);
        assertEquals("native_page_gesture",
                refused(() -> accept(PAGE, false, true, link)));
        assertEquals("native_page_gesture",
                refused(() -> accept(PAGE, true, false, link)));
        assertEquals("native_page_web_origin", refused(() ->
                accept("https://evil.example:8443/", true, true, link)));
        assertEquals("native_page_web_origin", refused(() ->
                accept("https://maintenance.example:9443/", true, true, link)));
        assertEquals("native_page_web_origin", refused(() ->
                accept("http://maintenance.example:8443/", true, true, link)));
        assertEquals("native_page_web_origin", refused(() ->
                accept(MAINTENANCE + "/#fragment", true, true, link)));
        assertEquals("native_page_web_origin", refused(() ->
                accept("https://user@maintenance.example:8443/", true, true, link)));
        assertEquals("native_page_web_path", refused(() ->
                accept(MAINTENANCE + "/admin", true, true, link)));
        assertEquals("native_page_web_path", refused(() ->
                accept(MAINTENANCE + "/?x=1", true, true, link)));
    }

    @Test public void editorAdmissionIsSeparateAndOnlyFromTheExactMarker() throws Exception {
        String pageHandoff = handoff("1", "2000", CONTENT, MAINTENANCE);
        String editorHandoff = pageHandoff.replace("kiosk://roaming/page#", "kiosk://roaming/editor#");
        PageHandoffPolicy.Accepted editor = acceptEditor(PAGE, true, true, editorHandoff);
        assertEquals(editorHandoff, editor.uri());
        assertEquals(2000, editor.expires());
        assertEquals(CONTENT, editor.contentOrigin());
        assertEquals(MAINTENANCE, editor.maintenanceOrigin());
        assertEquals("native_page_web_path",
                refused(() -> acceptEditor(MAINTENANCE + "/", true, true, editorHandoff)));
        assertEquals("native_page_web_path",
                refused(() -> acceptEditor(MAINTENANCE + "/pages", true, true, editorHandoff)));
        assertEquals("native_page_web_path",
                refused(() -> acceptEditor(MAINTENANCE + "/profile", true, true, editorHandoff)));
        assertEquals("native_page_expired",
                refused(() -> acceptEditor(PAGE, true, true, editorHandoff
                        .replace("expires=2000", "expires=1000"))));
        assertEquals("native_page_handoff",
                refused(() -> acceptEditor(PAGE, true, true, editorHandoff
                        .replace("/editor#", "/editor?#"))));
        assertEquals("native_page_content_origin",
                refused(() -> acceptEditor(PAGE, true, true, editorHandoff
                        .replace(encoded(CONTENT), encoded("https://other.example:443")))));
        assertEquals("native_page_gesture",
                refused(() -> acceptEditor(PAGE, false, true, editorHandoff)));
        assertEquals("native_page_handoff",
                refused(() -> acceptEditor(PAGE, true, true, pageHandoff)));
        assertEquals("native_page_handoff",
                refused(() -> accept(PAGE, true, true, editorHandoff)));
    }

    @Test public void refusesWrongHandoffShapeExpiryAndOriginBinding() throws Exception {
        String valid = handoff("1", "2000", CONTENT, MAINTENANCE);
        assertEquals("native_page_handoff",
                refused(() -> accept(PAGE, true, true,
                        valid.replace("kiosk://", "https://"))));
        assertEquals("native_page_handoff",
                refused(() -> accept(PAGE, true, true,
                        valid.replace("roaming", "other"))));
        assertEquals("native_page_handoff",
                refused(() -> accept(PAGE, true, true,
                        valid.replace("/page#", "/publish#"))));
        assertEquals("native_page_handoff",
                refused(() -> accept(PAGE, true, true,
                        valid.replace("#", "?x=1#"))));
        assertEquals("native_page_version", refused(() -> accept(PAGE, true, true,
                handoff("2", "2000", CONTENT, MAINTENANCE))));
        assertEquals("native_page_expired", refused(() -> accept(PAGE, true, true,
                handoff("1", "1000", CONTENT, MAINTENANCE))));
        assertEquals("native_page_content_origin", refused(() -> accept(PAGE, true, true,
                handoff("1", "2000", "https://other.example:443", MAINTENANCE))));
        assertEquals("native_page_maintenance_origin", refused(() -> accept(PAGE, true, true,
                handoff("1", "2000", CONTENT, "https://other.example:443"))));
        assertFalse(refused(() -> accept(PAGE, true, true,
                handoff("1", "2000", "https://other.example:443", MAINTENANCE))).contains(TOKEN));
    }

    @Test public void refusesNonCanonicalOrDuplicateFields() throws Exception {
        String valid = handoff("1", "2000", CONTENT, MAINTENANCE);
        assertEquals("native_page_handoff", refused(() -> accept(PAGE, true, true,
                valid + "&extra=1")));
        assertEquals("native_page_handoff", refused(() -> accept(PAGE, true, true,
                valid + "&token=" + TOKEN)));
        assertEquals("native_page_handoff", refused(() -> accept(PAGE, true, true,
                valid + "&")));
        assertEquals("native_page_handoff", refused(() -> accept(PAGE, true, true,
                valid.replace("version=1", "version"))));
        assertEquals("native_page_handoff", refused(() -> accept(PAGE, true, true,
                valid.replace(encoded(CONTENT), encoded(CONTENT) + "+"))));
        assertEquals("native_page_token", refused(() -> accept(PAGE, true, true,
                valid.replace(TOKEN, TOKEN.toUpperCase()))));
    }

    private static String refused(Throwing action) throws Exception {
        try {
            action.run();
            fail("accepted a page handoff that should be refused");
            return "";
        } catch (IOException refused) {
            return refused.getMessage();
        }
    }

    private interface Throwing {
        void run() throws Exception;
    }
}
