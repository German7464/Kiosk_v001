package org.kiosk.harness.publishing;

import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Strict top-level route policy for the Maintenance WebView. The trusted
 * Maintenance origin may show only the root/profile marker, the shared Pages
 * library and its exact target-preview GET. Subresources stay on the exact
 * Maintenance origin, plus static media from the exact pinned Content origin
 * for the preview. No route here grants signing authority; only the root
 * kiosk://roaming/page handoff can start a local review.
 */
public final class MaintenanceNavigationPolicy {
    private static final Set<String> PROFILES = Set.of(
            "tv-landscape", "tv-portrait", "kiosk-landscape", "kiosk-portrait");
    private static final String IDENTIFIER = "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$";
    private static final String HASH = "^[0-9a-f]{64}$";
    private final URI maintenance;
    private final URI content;

    public MaintenanceNavigationPolicy(String maintenanceOrigin, String contentOrigin) {
        maintenance = origin(maintenanceOrigin);
        if (maintenance == null) throw new IllegalArgumentException("unsafe_maintenance_origin");
        content = origin(contentOrigin);
    }

    public boolean navigation(String url) {
        URI uri = parse(url);
        if (uri == null || !exact(uri, maintenance) || uri.getRawUserInfo() != null) {
            return false;
        }
        String path = uri.getRawPath();
        String query = uri.getRawQuery();
        String fragment = uri.getRawFragment();
        if (DeviceAccessNative.OPEN_PATH.equals(path)) {
            return query == null && (fragment == null
                || (fragment.startsWith("voucher=") && DeviceAccessNative.validVoucher(fragment.substring(8))));
        }
        if (fragment != null) return false;
        if ("/".equals(path)) {
            return query == null || "kiosk_app=publication-v1".equals(query);
        }
        if ("/pages".equals(path) || "/profile".equals(path)) return query == null;
        if ("/editor/pages/target-preview".equals(path)) return previewQuery(query);
        return false;
    }

    /** Restrict the QR callback to the committed, exact-origin main shell pages. */
    public boolean deviceAccessScanSource(String url) {
        if (!navigation(url)) return false;
        URI uri = parse(url);
        return "/".equals(uri.getRawPath()) && "kiosk_app=publication-v1".equals(uri.getRawQuery());
    }

    /** Reopen only a normal, read-only shell page after authenticated route recovery. */
    public boolean recoverableGet(String method, String url) {
        if (!"GET".equals(method) || !navigation(url)) return false;
        String path = parse(url).getRawPath();
        return "/".equals(path) || "/pages".equals(path) || "/profile".equals(path);
    }

    public boolean resource(String url) {
        URI uri = parse(url);
        if (uri == null || uri.getRawUserInfo() != null) {
            return false;
        }
        if (uri.getRawFragment() != null) return DeviceAccessNative.OPEN_PATH.equals(uri.getRawPath()) && navigation(url);
        if (exact(uri, maintenance)) return true;
        if (content == null || !exact(uri, content)) return false;
        String path = uri.getRawPath();
        return path != null && path.startsWith("/static/");
    }

    private static boolean previewQuery(String query) {
        if (query == null || query.isEmpty()) return false;
        Map<String, String> values = new LinkedHashMap<>();
        for (String pair : query.split("&", -1)) {
            if (pair.isEmpty()) return false;
            int at = pair.indexOf('=');
            if (at <= 0) return false;
            String key = decode(pair.substring(0, at));
            String value = decode(pair.substring(at + 1));
            if (key == null || value == null || values.put(key, value) != null) return false;
        }
        if (!values.keySet().equals(Set.of("target", "device", "revision_sha256"))) return false;
        return PROFILES.contains(values.get("target"))
                && values.get("device").matches(IDENTIFIER)
                && values.get("revision_sha256").matches(HASH);
    }

    private static String decode(String value) {
        try {
            String decoded = URLDecoder.decode(value, StandardCharsets.UTF_8.name());
            for (int index = 0; index < decoded.length(); index++) {
                char character = decoded.charAt(index);
                if (character < 0x20 || character == 0x7f) return null;
            }
            return decoded;
        } catch (Exception invalid) {
            return null;
        }
    }

    private static URI origin(String value) {
        URI uri = parse(value);
        if (uri == null || !"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null
                || uri.getPort() <= 0 || uri.getPort() > 65535 || uri.getRawUserInfo() != null
                || uri.getRawQuery() != null || uri.getRawFragment() != null
                || (uri.getRawPath() != null && !uri.getRawPath().isEmpty())) {
            return null;
        }
        return uri;
    }

    private static boolean exact(URI uri, URI origin) {
        return origin != null && "https".equalsIgnoreCase(uri.getScheme())
                && uri.getHost() != null
                && uri.getHost().toLowerCase(Locale.ROOT)
                        .equals(origin.getHost().toLowerCase(Locale.ROOT))
                && uri.getPort() == origin.getPort();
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
