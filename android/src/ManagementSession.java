package org.screenaxis.client.lab;

import android.net.Uri;
import android.os.Handler;
import android.os.HandlerThread;
import android.text.TextUtils;
import android.webkit.WebMessage;
import android.webkit.WebMessagePort;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.UUID;

final class ManagementSession extends WebViewClient {
    private final String origin;
    private static String lastDevice;
    private static String lastRun;
    private static String lastCookie;
    private final String session;

    static synchronized void forget() {
        lastDevice = lastRun = lastCookie = null;
    }
    private final SiteConnection site;
    private final java.util.function.IntConsumer failure;
    private final byte[] adapter;
    private final HandlerThread channel = new HandlerThread("Management uploads");
    private WebMessagePort port;
    private String cookie;
    private String upload;
    private Uri target;
    private String type;
    private byte[] content;
    private int length;
    private String nextPath;
    private WebResourceResponse nextPage;
    private volatile boolean closed;

    ManagementSession(SiteConnection site, String device, byte[] adapter, java.util.function.IntConsumer failure) {
        synchronized (ManagementSession.class) {
            String binding = site.serverId + device;
            if (!binding.equals(lastDevice)) {
                forget();
                lastDevice = binding;
                lastRun = UUID.randomUUID().toString().replace("-", "");
            }
            session = lastRun;
            cookie = lastCookie;
        }
        this.site = site;
        this.adapter = adapter;
        this.failure = failure;
        origin = "https://" + site.serverId + ".management.invalid";
        channel.start();
    }

    String entry() {
        return origin + "/admin/posts";
    }

    private boolean allowed(Uri url) {
        String path = url.getPath();
        return origin.equals(url.getScheme() + "://" + url.getEncodedAuthority()) && path != null
            && (path.equals("/admin") || path.startsWith("/admin/") || path.startsWith("/static/")
                || path.startsWith("/api/") || path.equals("/preview") || path.equals("/tv")
                || path.equals("/kiosk") || path.equals("/kiosk/feed") || path.startsWith("/web/")
                || path.startsWith("/__axis/"));
    }

    @Override
    public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
        return !allowed(request.getUrl());
    }

    @Override
    public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
        if (port != null) port.close();
        port = null;
    }

    @Override
    public void onPageFinished(WebView view, String url) {
        if (closed || port != null || !allowed(Uri.parse(url))) return;
        WebMessagePort[] pair = view.createWebMessageChannel();
        port = pair[0];
        port.setWebMessageCallback(new WebMessagePort.WebMessageCallback() {
            @Override
            public void onMessage(WebMessagePort endpoint, WebMessage message) {
                if (closed) return;
                try {
                    endpoint.postMessage(new WebMessage(append(message.getData())));
                } catch (Exception error) {
                    if (!closed) endpoint.postMessage(new WebMessage("failed"));
                }
            }
        }, new Handler(channel.getLooper()));
        view.postWebMessage(new WebMessage("screenaxis.management", new WebMessagePort[]{pair[1]}), Uri.parse(origin));
    }

    void close() {
        closed = true;
        if (port != null) port.close();
        channel.quitSafely();
    }

    private synchronized String append(String message) throws Exception {
        Data.require(!closed && message.length() < 100000);
        JSONObject packet = new JSONObject(message);
        String id = packet.getString("id");
        Data.require(id.matches("[a-f0-9]{32}"));
        if (packet.has("size")) {
            int size = packet.getInt("size");
            Data.require(size >= 0 && size <= 20 * 1024 * 1024);
            Uri path = Uri.parse(origin + packet.getString("path"));
            Data.require(allowed(path) && path.getPath().startsWith("/admin"));
            target = path;
            type = packet.getString("type");
            upload = id;
            length = 0;
            content = new byte[size];
        } else {
            Data.require(id.equals(upload));
            byte[] data = Base64.getDecoder().decode(packet.getString("data"));
            Data.require(data.length <= 65536 && length + data.length <= content.length);
            System.arraycopy(data, 0, content, length, data.length);
            length += data.length;
        }
        return id;
    }

    private WebResourceResponse response(int status, String mime, Map<String, String> headers, byte[] bytes) {
        Map<String, String> safe = new HashMap<>(headers);
        safe.put("Cache-Control", "no-store");
        safe.put("X-Content-Type-Options", "nosniff");
        safe.put("Referrer-Policy", "no-referrer");
        return new WebResourceResponse(mime, "UTF-8", status, status < 400 ? "OK" : "Unavailable", safe,
            new ByteArrayInputStream(bytes));
    }

    private synchronized WebResourceResponse commit(JSONObject headers, String id) throws Exception {
        Data.require(upload != null && upload.equals(id) && length == content.length);
        byte[] body = content;
        content = null;
        upload = null;
        try {
            return forward("POST", target, headers.put("Content-Type", type), body);
        } finally {
            Arrays.fill(body, (byte) 0);
        }
    }

    @Override
    public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
        Uri url = request.getUrl();
        if (closed || !allowed(url) || !"GET".equals(request.getMethod())) {
            return response(403, "text/plain", Map.of(), new byte[0]);
        }
        try {
            String path = url.getPath();
            if (path.equals("/__axis/adapter.js")) return response(200, "text/javascript", Map.of(), adapter);
            JSONObject headers = new JSONObject();
            String id = null;
            for (Map.Entry<String, String> header : request.getRequestHeaders().entrySet()) {
                for (String name : new String[]{"Accept", "Range", "X-CSRF-Token"}) {
                    if (name.equalsIgnoreCase(header.getKey())) headers.put(name, header.getValue());
                }
                if ("X-Axis-Upload".equalsIgnoreCase(header.getKey())) id = header.getValue();
            }
            if (path.equals("/__axis/commit") && !request.isForMainFrame()) return commit(headers, id);
            return forward("GET", url, headers, new byte[0]);
        } catch (Exception error) {
            if (error instanceof SiteConnection.Failure && ((SiteConnection.Failure) error).status == 403) {
                failure.accept(R.string.denied);
            } else if (request.isForMainFrame()) {
                failure.accept(R.string.login_failed);
            }
            return response(503, "text/plain", Map.of("X-Axis-Offline", "1"), new byte[0]);
        }
    }

    private synchronized WebResourceResponse forward(String method, Uri url, JSONObject headers, byte[] body) throws Exception {
        Data.require(!closed);
        if (url.toString().equals(nextPath) && method.equals("GET")) {
            WebResourceResponse result = nextPage;
            nextPage = null;
            nextPath = null;
            return result;
        }
        if (cookie != null) headers.put("Cookie", cookie);
        JSONObject meta = new JSONObject().put("session", session).put("method", method).put("path", url.getPath())
            .put("query", url.getEncodedQuery() == null ? "" : url.getEncodedQuery()).put("headers", headers);
        byte[] prefix = (meta.toString() + "\n").getBytes(StandardCharsets.UTF_8);
        Data.require(prefix.length <= 8193);
        byte[] data = Arrays.copyOf(prefix, prefix.length + body.length);
        System.arraycopy(body, 0, data, prefix.length, body.length);
        byte[] result;
        try {
            result = site.manage(data);
        } finally {
            Arrays.fill(data, (byte) 0);
        }
        int end = 0;
        while (end <= 8192 && end < result.length && result[end] != '\n') end++;
        Data.require(end > 0 && end <= 8192 && end < result.length);
        JSONObject reply = Data.json(Arrays.copyOfRange(result, 0, end));
        JSONObject fields = reply.getJSONObject("headers");
        int status = reply.getInt("status");
        Data.require(status >= 200 && status <= 599);
        if (fields.has("Set-Cookie")) {
            cookie = fields.getString("Set-Cookie").split(";", 2)[0];
            synchronized (ManagementSession.class) {
                if (session.equals(lastRun)) lastCookie = cookie;
            }
        }
        if (status >= 300 && status < 400) {
            String redirect = fields.getString("Location");
            Data.require(redirect.startsWith("/") && !redirect.startsWith("//") && !redirect.contains("\\") && allowed(Uri.parse(origin + redirect)));
            if (method.equals("POST")) return response(200, "text/plain", Map.of("X-Axis-Location", redirect), new byte[0]);
            String html = "<!doctype html><meta http-equiv=\"refresh\" content=\"0;url=" + TextUtils.htmlEncode(redirect) + "\">";
            return response(200, "text/html", Map.of(), html.getBytes(StandardCharsets.UTF_8));
        }
        String mime = fields.optString("Content-Type", "application/octet-stream").split(";")[0];
        Map<String, String> outgoing = new HashMap<>();
        for (String name : new String[]{"Content-Range", "Accept-Ranges", "X-Kiosk-Update", "X-Frame-Options", "Retry-After"}) {
            if (fields.has(name)) outgoing.put(name, fields.getString(name));
        }
        byte[] bytes = Arrays.copyOfRange(result, end + 1, result.length);
        if (mime.equals("text/html")) {
            outgoing.put("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                + "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' blob:; frame-src 'self'; "
                + "frame-ancestors 'self'; form-action 'self'; base-uri 'none'");
            String html = new String(bytes, StandardCharsets.UTF_8).replace("<head>", "<head><script src=\"/__axis/adapter.js\"></script>");
            bytes = html.getBytes(StandardCharsets.UTF_8);
            if (method.equals("POST")) {
                String path = url.getEncodedPath() + "?result=" + UUID.randomUUID();
                nextPath = origin + path;
                nextPage = response(status, mime, outgoing, bytes);
                return response(200, "text/plain", Map.of("X-Axis-Document", path), new byte[0]);
            }
        }
        return response(status, mime, outgoing, bytes);
    }
}
