package org.kiosk.harness.publishing;

import java.net.URI;
import java.util.Set;

/**
 * Exact policy for the app-owned local review WebView. Only the fixed origin,
 * fixed document and fixed action paths are reachable; every action is a real
 * top-level gesture on the current document. No query, fragment or subframe is
 * ever accepted, and unknown origins are always blocked.
 */
public final class ReviewNavigation {
    public static final String ORIGIN = "https://review.kiosk.invalid";
    public static final String INDEX = ORIGIN + "/index.html";
    public static final Set<String> RESOURCES = Set.of(
            "/index.html", "/review.css", "/review.js", "/messages.json", "/projection.json");
    private static final Set<String> ACTIONS =
            Set.of("/confirm", "/cancel", "/return", "/retry");

    public enum Action { RESOURCE, CONFIRM, CANCEL, RETURN, RETRY, BLOCK }

    private ReviewNavigation() {}

    /** A subresource request may be served only from the exact local origin. */
    public static boolean resource(String url) {
        URI uri = parse(url);
        if (uri == null || !exactOrigin(uri) || uri.getRawQuery() != null
                || uri.getRawFragment() != null || uri.getRawUserInfo() != null) {
            return false;
        }
        return RESOURCES.contains(uri.getRawPath());
    }

    public static boolean sameDocument(String url) {
        URI uri = parse(url);
        return uri != null && exactOrigin(uri) && "/index.html".equals(uri.getRawPath())
                && uri.getRawQuery() == null && uri.getRawFragment() == null
                && uri.getRawUserInfo() == null;
    }

    public static Action classify(String currentPage, boolean topFrame, boolean gesture,
            String url, String state) {
        URI uri = parse(url);
        if (uri == null || !exactOrigin(uri) || uri.getRawUserInfo() != null
                || uri.getRawFragment() != null) {
            return Action.BLOCK;
        }
        String path = uri.getRawPath();
        if (path == null) return Action.BLOCK;
        if (RESOURCES.contains(path)) {
            return uri.getRawQuery() == null ? Action.RESOURCE : Action.BLOCK;
        }
        if (!ACTIONS.contains(path) || uri.getRawQuery() != null || !topFrame
                || !gesture || !sameDocument(currentPage)) {
            return Action.BLOCK;
        }
        switch (path) {
            case "/confirm":
                return "review".equals(state) ? Action.CONFIRM : Action.BLOCK;
            case "/cancel":
                return ("review".equals(state) || "pending_retry".equals(state))
                        ? Action.CANCEL : Action.BLOCK;
            case "/retry":
                return "pending_retry".equals(state) ? Action.RETRY : Action.BLOCK;
            case "/return":
                return "submitting".equals(state) ? Action.BLOCK : Action.RETURN;
            default:
                return Action.BLOCK;
        }
    }

    public static boolean exactOrigin(URI uri) {
        if (!"https".equals(uri.getScheme()) || !"review.kiosk.invalid".equals(uri.getHost())) {
            return false;
        }
        int port = uri.getPort();
        return port == -1 || port == 443;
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
