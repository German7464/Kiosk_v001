package org.kiosk.harness.publishing;

import org.junit.Test;
import static org.junit.Assert.*;

public class MaintenanceNavigationPolicyTest {
    private static final String M = "https://maint.example:8443";
    private static final String C = "https://content.example:9443";
    private static final String HASH = "a".repeat(64);
    private static final MaintenanceNavigationPolicy POLICY =
            new MaintenanceNavigationPolicy(M, C);

    @Test public void allowsOnlyTheSharedTopLevelRoutes() {
        assertTrue(POLICY.navigation(M + "/"));
        assertTrue(POLICY.navigation(M + "/?kiosk_app=publication-v1"));
        assertTrue(POLICY.navigation(M + "/pages"));
        assertTrue(POLICY.navigation(M + "/profile"));
        assertFalse(POLICY.navigation(M + "/?x=1"));
        assertFalse(POLICY.navigation(M + "/pages?x=1"));
        assertFalse(POLICY.navigation(M + "/editor/pages/objects"));
        assertFalse(POLICY.navigation(M + "/admin"));
        assertFalse(POLICY.navigation("https://other.example:8443/pages"));
        assertFalse(POLICY.navigation("https://maint.example:9443/pages"));
        assertFalse(POLICY.navigation("http://maint.example:8443/pages"));
        assertFalse(POLICY.navigation(M + "/pages#x"));
    }

    @Test public void acceptsOnlyTheExactTargetPreviewGet() {
        String base = M + "/editor/pages/target-preview";
        String query = "revision_sha256=" + HASH + "&device=screen-1&target=kiosk-landscape";
        assertTrue(POLICY.navigation(base + "?" + query));
        assertTrue(POLICY.navigation(base + "?target=tv-portrait&device=screen-1&revision_sha256=" + HASH));
        assertFalse(POLICY.navigation(base));
        assertFalse(POLICY.navigation(base + "?"));
        assertFalse(POLICY.navigation(base + "?device=screen-1&target=kiosk-landscape"));
        assertFalse(POLICY.navigation(base + "?" + query + "&extra=1"));
        assertFalse(POLICY.navigation(base + "?" + query + "&device=screen-2"));
        assertFalse(POLICY.navigation(base + "?revision_sha256=" + HASH
                + "&device=screen-1&target=phone"));
        assertFalse(POLICY.navigation(base + "?revision_sha256=short&device=screen-1&target=kiosk-landscape"));
        assertFalse(POLICY.navigation(base + "?revision_sha256=" + HASH
                + "&device=/bad&target=kiosk-landscape"));
    }

    @Test public void keepsSubresourcesOnTheTwoPinnedOrigins() {
        assertTrue(POLICY.resource(M + "/static/css/page_library.css"));
        assertTrue(POLICY.resource(M + "/static/js/page_library.js?v=1"));
        assertTrue(POLICY.resource(M + "/editor/pages/plan"));
        assertTrue(POLICY.resource(C + "/static/uploads/notice.png"));
        assertFalse(POLICY.resource(C + "/api/state"));
        assertFalse(POLICY.resource("https://other.example:9443/static/a.png"));
        assertFalse(POLICY.resource(M + "/index.html#x"));
    }

    @Test public void recoversOnlyReadOnlyShellGetsWithoutResubmittingAccessOrEditorActions() {
        assertTrue(POLICY.recoverableGet("GET", M + "/?kiosk_app=publication-v1"));
        assertTrue(POLICY.recoverableGet("GET", M + "/profile"));
        assertTrue(POLICY.recoverableGet("GET", M + "/pages"));
        assertFalse(POLICY.recoverableGet("POST", M + "/pages"));
        assertFalse(POLICY.recoverableGet("GET", M + "/device-access/open#voucher=" + HASH));
        assertFalse(POLICY.recoverableGet("GET", M + "/editor/pages/target-preview?revision_sha256="
                + HASH + "&device=screen-1&target=kiosk-landscape"));
        assertFalse(POLICY.recoverableGet("GET", C + "/pages"));
    }

    @Test public void refusesAnUnsafeMaintenanceOrigin() {
        assertThrows(IllegalArgumentException.class,
                () -> new MaintenanceNavigationPolicy("http://maint.example:8443", C));
        assertThrows(IllegalArgumentException.class,
                () -> new MaintenanceNavigationPolicy("https://maint.example", C));
    }
}
