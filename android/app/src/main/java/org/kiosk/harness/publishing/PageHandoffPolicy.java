package org.kiosk.harness.publishing;

import java.io.IOException;
import java.net.URI;
import java.util.Map;
import static org.kiosk.harness.delivery.DeliveryProtocol.refuse;

/**
 * Pure exact-origin and user-initiated handoff policy for the Maintenance WebView.
 * The target token is never returned; only the already validated handoff URI is passed
 * to the native publisher, which parses and verifies it again.
 */
public final class PageHandoffPolicy {
    public record Accepted(String uri, long expires, String contentOrigin, String maintenanceOrigin) {}

    private PageHandoffPolicy() {}

    public static Accepted accept(String currentPage, boolean topFrame, boolean gesture,
            String handoffUrl, String contentOrigin, String maintenanceOrigin, long now)
            throws IOException {
        return accept("/page", currentPage, topFrame, gesture, handoffUrl,
                contentOrigin, maintenanceOrigin, now);
    }

    /** Editor admission has its own exact intent path and can never open a page review. */
    public static Accepted acceptEditor(String currentPage, boolean topFrame, boolean gesture,
            String handoffUrl, String contentOrigin, String maintenanceOrigin, long now)
            throws IOException {
        return accept("/editor", currentPage, topFrame, gesture, handoffUrl,
                contentOrigin, maintenanceOrigin, now);
    }

    private static Accepted accept(String expectedPath, String currentPage, boolean topFrame,
            boolean gesture, String handoffUrl, String contentOrigin, String maintenanceOrigin,
            long now) throws IOException {
        if (!topFrame || !gesture) refuse("native_page_gesture");
        NativePageProtocol.origin(contentOrigin);
        NativePageProtocol.origin(maintenanceOrigin);
        exactMaintenancePage(currentPage, maintenanceOrigin);
        URI target = parse(handoffUrl);
        if (target == null || !"kiosk".equals(target.getScheme())
                || !"roaming".equals(target.getHost()) || !expectedPath.equals(target.getRawPath())
                || target.getRawQuery() != null || target.getRawUserInfo() != null
                || target.getPort() != -1 || target.getRawFragment() == null) {
            refuse("native_page_handoff");
        }
        Map<String,String> fragment = NativePageProtocol.fragment(target.getRawFragment());
        NativePageProtocol.Handoff handoff = NativePageProtocol.handoff(fragment, now);
        if (!contentOrigin.equals(handoff.contentOrigin())) refuse("native_page_content_origin");
        if (!maintenanceOrigin.equals(handoff.maintenanceOrigin())) refuse("native_page_maintenance_origin");
        return new Accepted(handoffUrl, handoff.expires(), handoff.contentOrigin(),
                handoff.maintenanceOrigin());
    }

    private static void exactMaintenancePage(String value, String maintenanceOrigin) throws IOException {
        URI page = parse(value);
        if (page == null || !"https".equals(page.getScheme()) || page.getHost() == null
                || page.getPort() <= 0 || page.getRawUserInfo() != null
                || page.getRawFragment() != null
                || !maintenanceOrigin.equals("https://" + page.getHost() + ":" + page.getPort())) {
            refuse("native_page_web_origin");
        }
        // Bare root may render the Maintenance UI, but only the exact marker
        // document may initiate a native page ticket.
        if (!"/".equals(page.getRawPath())
                || !"kiosk_app=publication-v1".equals(page.getRawQuery())) {
            refuse("native_page_web_path");
        }
    }

    private static URI parse(String value) {
        if (value == null || value.isEmpty() || value.indexOf('\r') >= 0 || value.indexOf('\n') >= 0) {
            return null;
        }
        try {
            return new URI(value);
        } catch (Exception invalid) {
            return null;
        }
    }
}
