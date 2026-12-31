package org.screenaxis.client.lab;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.Base64;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLException;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.TrustManagerFactory;
import javax.net.ssl.X509TrustManager;

final class SiteConnection {
    static final class Failure extends IOException {
        final String reason;
        final int retry;
        final int status;

        Failure(int status, String reason, int retry) {
            this.status = status;
            this.reason = reason;
            this.retry = retry;
        }
    }

    private static final class Candidate implements X509TrustManager {
        X509Certificate proposed;

        public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }

        public void checkClientTrusted(X509Certificate[] chain, String authType) throws CertificateException {
            throw new CertificateException();
        }

        public void checkServerTrusted(X509Certificate[] chain, String authType) throws CertificateException {
            if (chain.length == 2) proposed = chain[1];
            throw new CertificateException("Certificate requires confirmation");
        }
    }

    private static final int TIMEOUT = 5000;
    private static final String HOST = "screenaxis.local";
    final ServerCandidate endpoint;
    final String verification;
    final String authority;
    final String serverId;
    final String name;
    final boolean alternate;
    private final SSLSocketFactory sockets;
    private final DeviceKey key;
    private String nonce;
    JSONObject assigned;
    JSONObject exitGrant;
    String recoveryKey;
    private boolean feedProtocol;
    boolean software;

    private static X509Certificate propose(ServerCandidate endpoint) throws Exception {
        Candidate candidate = new Candidate();
        SSLContext probe = SSLContext.getInstance("TLS");
        probe.init(null, new TrustManager[]{candidate}, null);
        try (Socket tcp = new Socket(Proxy.NO_PROXY)) {
            tcp.connect(new InetSocketAddress(endpoint.host, endpoint.port), TIMEOUT);
            tcp.setSoTimeout(TIMEOUT);
            try (SSLSocket tls = (SSLSocket) probe.getSocketFactory().createSocket(tcp, HOST, endpoint.port, true)) {
                tls.startHandshake();
                throw new SecurityException();
            } catch (SSLException error) {
                if (candidate.proposed == null) throw error;
            }
        }
        X509Certificate ca = candidate.proposed;
        Data.require(ca.getBasicConstraints() >= 0);
        ca.verify(ca.getPublicKey());
        return ca;
    }

    static String verification(byte[] root, DeviceKey device) throws Exception {
        MessageDigest check = MessageDigest.getInstance("SHA-256");
        check.update(root);
        return Data.hex(check.digest(device.publicKey)).substring(0, 24);
    }

    SiteConnection(ServerCandidate address, JSONObject approved) throws Exception {
        this(address, approved, null);
    }

    SiteConnection(ServerCandidate address, JSONObject approved, DeviceKey manager) throws Exception {
        this(address, approved, manager, approved != null && approved.optBoolean("alternate"), false);
    }

    static SiteConnection destination(ServerCandidate address, JSONObject profile) throws Exception {
        return new SiteConnection(address, null, null, !profile.optBoolean("alternate"), true);
    }

    private SiteConnection(ServerCandidate address, JSONObject approved, DeviceKey manager, boolean alternate, boolean fresh) throws Exception {
        Data.require(manager == null || approved != null);
        this.alternate = alternate;
        endpoint = address;
        X509Certificate ca = approved == null ? propose(endpoint)
            : (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(
                new ByteArrayInputStream(Base64.getDecoder().decode(approved.getString("ca"))));
        ca.checkValidity();
        authority = Base64.getEncoder().encodeToString(ca.getEncoded());
        KeyStore anchors = KeyStore.getInstance(KeyStore.getDefaultType());
        anchors.load(null, null);
        anchors.setCertificateEntry("installation", ca);
        TrustManagerFactory factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        factory.init(anchors);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, factory.getTrustManagers(), null);
        sockets = context.getSocketFactory();
        DeviceKey display = fresh ? DeviceKey.staged(alternate) : new DeviceKey(approved == null, false, alternate);
        key = manager == null ? display : manager;
        verification = verification(ca.getEncoded(), display);
        JSONObject site = identify();
        serverId = site.getString("server_id");
        Data.require(serverId.matches("[0-9a-f]{32}"));
        if (approved != null) {
            Data.require(serverId.equals(approved.getString("server_id")) && verification.equals(approved.getString("verification")));
        }
        name = site.getString("name");
        Data.require(name.length() <= 160 && !name.matches("(?s).*\\p{C}.*"));
    }

    private JSONObject identify() throws Exception {
        JSONObject site = Data.json(request("identity", null, 4096));
        nonce = site.getString("nonce");
        return site;
    }

    private byte[] request(String action, byte[] body, int limit) throws Exception {
        boolean management = action.equals("manage");
        URL url = endpoint.httpsOrigin().resolve("/v1/" + action).toURL();
        HttpsURLConnection http = (HttpsURLConnection) url.openConnection(Proxy.NO_PROXY);
        try {
            http.setConnectTimeout(TIMEOUT);
            http.setReadTimeout(management ? 60000 : TIMEOUT);
            http.setInstanceFollowRedirects(false);
            http.setSSLSocketFactory(sockets);
            http.setHostnameVerifier((host, session) -> HttpsURLConnection.getDefaultHostnameVerifier().verify(HOST, session));
            http.setUseCaches(false);
            http.setRequestProperty("Accept-Encoding", "identity");
            if (body != null) {
                Data.require(nonce != null && nonce.matches("[0-9a-f]{64}"));
                String header = "screenaxis-v1\n" + serverId + "\n" + action + "\n" + nonce + "\n";
                http.setRequestMethod("POST");
                http.setRequestProperty("Content-Type", management ? "application/octet-stream" : "application/json");
                http.setRequestProperty("X-Axis-Key", Base64.getEncoder().encodeToString(key.publicKey));
                http.setRequestProperty("X-Axis-Nonce", nonce);
                http.setRequestProperty("X-Axis-Signature", key.sign(header.getBytes(StandardCharsets.US_ASCII), body));
                nonce = null;
                http.setDoOutput(true);
                http.setFixedLengthStreamingMode(body.length);
                try (OutputStream out = http.getOutputStream()) {
                    out.write(body);
                }
            }
            int status = http.getResponseCode();
            feedProtocol = "1".equals(http.getHeaderField("X-Axis-Feeds"));
            nonce = http.getHeaderField("X-Axis-Nonce");
            if (status != 200) {
                int after = http.getHeaderFieldInt("Retry-After", 0);
                String reason = "";
                try (InputStream stream = http.getErrorStream()) {
                    if (stream != null) reason = Data.json(Data.read(stream, 4096)).optString("error");
                }
                throw new Failure(status, reason, Math.max(0, after));
            }
            boolean binary = action.equals("fetch") || action.equals("software-chunk");
            String type = http.getContentType();
            Data.require(type != null && type.split(";")[0].equals(binary || management ? "application/octet-stream" : "application/json"));
            if (action.equals("heartbeat")) {
                String profile = http.getHeaderField("X-Axis-Profile");
                assigned = profile == null ? null : Data.json(Base64.getDecoder().decode(profile));
                recoveryKey = http.getHeaderField("X-Axis-Recovery");
                String exit = http.getHeaderField("X-Axis-Kiosk-Exit");
                exitGrant = exit == null ? null : Data.json(Base64.getDecoder().decode(exit));
                software = "1".equals(http.getHeaderField("X-Axis-Software"));
            }
            if (binary) Data.require(http.getContentLengthLong() == limit);
            try (InputStream in = http.getInputStream()) {
                byte[] result = Data.read(in, limit);
                if (binary) Data.require(result.length == limit);
                return result;
            }
        } finally {
            http.disconnect();
        }
    }

    private byte[] post(String action, JSONObject payload, int limit) throws Exception {
        return post(action, payload.toString().getBytes(StandardCharsets.UTF_8), limit);
    }

    byte[] manage(byte[] content) throws Exception {
        Data.require(content.length <= 20 * 1024 * 1024 + 8192);
        return post("manage", content, 32 * 1024 * 1024 + 8192);
    }

    private synchronized byte[] post(String action, byte[] content, int limit) throws Exception {
        if (nonce != null) {
            try {
                return request(action, content, limit);
            } catch (Failure error) {
                if (error.status != 401 || !error.reason.equals("invalid_nonce")) throw error;
            }
        }
        Data.require(serverId.equals(identify().getString("server_id")));
        return request(action, content, limit);
    }

    JSONObject invoke(String action, JSONObject payload) throws Exception {
        if (action.equals("heartbeat")) {
            if (nonce == null) Data.require(serverId.equals(identify().getString("server_id")));
            if (feedProtocol) payload.put("feed_model", "group-feeds-v1");
        }
        int limit = action.equals("heartbeat") ? 8 * 1024 * 1024 : action.equals("software") ? 96 * 1024 : 8192;
        return Data.json(post(action, payload, limit));
    }

    byte[] softwareChunk(String operation, long offset, int size) throws Exception {
        return post("software-chunk", new JSONObject().put("id", operation).put("offset", offset).put("length", size), size);
    }

    byte[] fetch(long generation, String digest, long offset, int size) throws Exception {
        return post("fetch", new JSONObject().put("generation", generation).put("sha256", digest)
            .put("offset", offset).put("length", size), size);
    }
}
