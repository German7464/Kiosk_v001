package org.screenaxis.client.lab;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FilterInputStream;
import java.io.InputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;

import android.net.Uri;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;

final class SavedDisplay extends WebViewClient {
    static final String ORIGIN = "https://appassets.androidplatform.net";
    private static final String POLICY = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        + "img-src 'self' data:; media-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'";
    private static final Map<String, String> TYPES = Map.of("jpg", "image/jpeg", "png", "image/png", "mp3", "audio/mpeg",
        "js", "text/javascript", "css", "text/css", "ico", "image/x-icon", "svg", "image/svg+xml");
    private final String mode;
    private final String language;
    private final Pages pages;
    private final byte[] display;
    private final byte[] version;
    private final Map<String, File> media;
    final Set<Long> posts;
    final long generation;
    final String pagesVersion;
    private final String revision;

    SavedDisplay(JSONObject profile, JSONObject manifest, Pages pages, Map<String, File> media, Set<Long> ids) throws Exception {
        this.pages = pages;
        pagesVersion = pages.version;
        this.media = media;
        posts = ids;
        mode = profile.getString("mode");
        language = profile.getString("language");
        generation = manifest.getLong("generation");
        JSONObject content = manifest.getJSONObject("display");
        revision = Data.hex(Data.hash(content.toString().getBytes(StandardCharsets.UTF_8)));
        display = content.put("local_volume", profile.getInt("volume")).put("local_revision", revision)
            .put("local_report", true).put("local_generation", generation)
            .toString().getBytes(StandardCharsets.UTF_8);
        version = new JSONObject().put("web_version", pages.version).put("web_integrity", pages.integrity)
            .put("content_version", content.getLong("content_version")).put("appearance", content.getJSONObject("appearance"))
            .put("local_revision", revision).put("local_report", true).put("local_generation", generation)
            .toString().getBytes(StandardCharsets.UTF_8);
    }

    boolean matches(JSONObject report) {
        return report != null && report.optLong("generation") == generation
            && revision.equals(report.optString("revision")) && pages.version.equals(report.optString("pages"))
            && report.has("post") && (report.isNull("post") || posts.contains(report.optLong("post")));
    }

    String entry() {
        return ORIGIN + "/" + mode;
    }

    private String document(Uri url) {
        if (!ORIGIN.equals(url.getScheme() + "://" + url.getEncodedAuthority())) return null;
        String path = url.getEncodedPath();
        if (mode.equals("tv")) return "/tv".equals(path) ? "tv" : null;
        if ("/kiosk".equals(path)) return "home";
        if ("/kiosk/feed".equals(path)) return "feed";
        return null;
    }

    @Override
    public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
        return !request.isForMainFrame() || document(request.getUrl()) == null;
    }

    private WebResourceResponse response(String type, byte[] content) {
        if (content == null) return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found",
            Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
        return new WebResourceResponse(type, "UTF-8", 200, "OK", headers(), new ByteArrayInputStream(content));
    }

    private Map<String, String> headers() {
        return new HashMap<>(Map.of("Cache-Control", "no-store", "Content-Security-Policy", POLICY,
            "Referrer-Policy", "no-referrer", "X-Content-Type-Options", "nosniff"));
    }

    @Override
    public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
        Uri url = request.getUrl();
        if (!"GET".equals(request.getMethod()) || !ORIGIN.equals(url.getScheme() + "://" + url.getEncodedAuthority())) return response("", null);
        String path = url.getEncodedPath();
        if (request.isForMainFrame()) {
            String name = document(url);
            return response("text/html", name == null ? null : pages.files.get(language + "/" + name + ".html"));
        }
        if ("/api/version".equals(path)) return response("application/json", version);
        if ("/api/saved-display".equals(path)) {
            String screen = url.getQueryParameter("screen");
            return response("application/json", screen == null || mode.equals(screen) ? display : null);
        }
        String prefix = "/web/" + pages.version + "/";
        if (path == null) return response("", null);
        String type = TYPES.get(path.substring(path.lastIndexOf('.') + 1));
        if (type == null) return response("", null);
        if (path.startsWith(prefix + "static/")) return response(type, pages.files.get(path.substring(prefix.length())));
        File file = media.get(path);
        if (file != null) {
            try {
                String range = null;
                for (Map.Entry<String, String> header : request.getRequestHeaders().entrySet()) {
                    if (header.getKey().equalsIgnoreCase("range")) range = header.getValue();
                }
                return media(file, type, range);
            } catch (IOException | NumberFormatException ignored) {}
        }
        return response("", null);
    }

    private WebResourceResponse media(File file, String type, String range) throws IOException {
        long size = file.length();
        long start = 0;
        long end = size - 1;
        Map<String, String> headers = headers();
        headers.put("Accept-Ranges", "bytes");
        if (range != null) {
            if (range.matches("bytes=[0-9]+-[0-9]*")) {
                String[] parts = range.substring(6).split("-", -1);
                start = Long.parseLong(parts[0]);
                if (!parts[1].isEmpty()) end = Math.min(end, Long.parseLong(parts[1]));
            } else if (range.matches("bytes=-[0-9]+")) {
                start = Math.max(0, size - Long.parseLong(range.substring(7)));
            } else {
                start = size;
            }
            if (start > end) {
                headers.put("Content-Range", "bytes */" + size);
                return new WebResourceResponse("text/plain", null, 416, "Range Not Satisfiable", headers, new ByteArrayInputStream(new byte[0]));
            }
            headers.put("Content-Range", "bytes " + start + "-" + end + "/" + size);
        }
        final long length = end - start + 1;
        headers.put("Content-Length", Long.toString(length));
        FileInputStream input = new FileInputStream(file);
        try {
            input.getChannel().position(start);
            InputStream chunk = new FilterInputStream(input) {
                private long remaining = length;

                public int read() throws IOException {
                    if (remaining == 0) return -1;
                    int result = in.read();
                    if (result >= 0) remaining--;
                    return result;
                }

                public int read(byte[] b, int offset, int len) throws IOException {
                    if (remaining == 0) return -1;
                    int n = in.read(b, offset, (int) Math.min(len, remaining));
                    if (n > 0) remaining -= n;
                    return n;
                }
            };
            return new WebResourceResponse(type, null, range == null ? 200 : 206, range == null ? "OK" : "Partial Content", headers, chunk);
        } catch (IOException | RuntimeException error) {
            input.close();
            throw error;
        }
    }
}
