package org.kiosk.harness.delivery;

import static org.junit.Assert.*;

import java.io.InputStream;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.Proxy;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.cert.Certificate;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLHandshakeException;
import javax.net.ssl.SSLServerSocket;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import org.kiosk.harness.core.LocalView;

public class RoutedTlsTest {
    @Rule public TemporaryFolder temporary = new TemporaryFolder();
    private static final char[] FIXTURE_PASSWORD = "test-only".toCharArray();

    private KeyStore fixture(String address, boolean maintenance) throws Exception {
        Path file = temporary.getRoot().toPath().resolve("fixture-" + address + ".p12");
        keytool(file, "-genkeypair", "-alias", "test",
                "-dname", "CN=Disposable Android transport test", "-keyalg", "RSA", "-keysize", "2048",
                "-ext", "bc=ca:true", "-ext", "san=ip:" + address);
        if (maintenance) {
            Path request = temporary.getRoot().toPath().resolve("tls-fixture.req");
            Path reply = temporary.getRoot().toPath().resolve("tls-fixture.crt");
            keytool(file, "-genkeypair", "-alias", "issuer", "-dname", "CN=Disposable Maintenance issuer",
                    "-keyalg", "EC", "-ext", "bc=ca:true");
            keytool(file, "-certreq", "-alias", "test", "-file", request.toString());
            keytool(file, "-gencert", "-alias", "issuer", "-infile", request.toString(),
                    "-outfile", reply.toString(), "-ext", "san=ip:" + address, "-ext", "bc=ca:false");
            keytool(file, "-importcert", "-alias", "test", "-file", reply.toString(), "-noprompt");
        }
        KeyStore store = KeyStore.getInstance("PKCS12");
        try (InputStream input = Files.newInputStream(file)) {
            store.load(input, FIXTURE_PASSWORD);
        }
        // A serving process has only its leaf private key and the public chain.
        KeyStore serving = KeyStore.getInstance("PKCS12");
        serving.load(null, FIXTURE_PASSWORD);
        serving.setKeyEntry("test", store.getKey("test", FIXTURE_PASSWORD),
                FIXTURE_PASSWORD, store.getCertificateChain("test"));
        return serving;
    }

    private static void keytool(Path file, String... options) throws Exception {
        Path bin = Path.of(System.getProperty("java.home"), "bin");
        Path keytool = bin.resolve(Files.isRegularFile(bin.resolve("keytool.exe")) ? "keytool.exe" : "keytool");
        var command = new ArrayList<>(List.of(keytool.toString(), "-keystore", file.toString(),
                "-storetype", "PKCS12", "-storepass", new String(FIXTURE_PASSWORD)));
        command.addAll(List.of(options));
        if ("-genkeypair".equals(options[0]) || "-gencert".equals(options[0])) {
            command.addAll(List.of("-validity", "1"));
        }
        Process task = new ProcessBuilder(command).redirectErrorStream(true).start();
        if (!task.waitFor(15, TimeUnit.SECONDS)) {
            task.destroyForcibly();
            fail("keytool fixture timed out");
        }
        assertEquals(new String(task.getInputStream().readAllBytes()), 0, task.exitValue());
    }

    private void exchange(String certificateAddress, boolean wrongPin, boolean allowed,
                          boolean routed, boolean diagnostics, boolean maintenance) throws Exception {
        String original = routed ? "127.0.0.2" : "127.0.0.1";
        Inet4Address route = (Inet4Address) InetAddress.getByName("127.0.0.1");
        KeyStore store = fixture(certificateAddress, maintenance);
        var keyManagers = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        keyManagers.init(store, FIXTURE_PASSWORD);
        SSLContext server = SSLContext.getInstance("TLS");
        server.init(keyManagers.getKeyManagers(), null, null);

        Certificate leaf = store.getCertificate("test");
        Certificate trusted = maintenance ? store.getCertificateChain("test")[1] : leaf;
        String encoded = Base64.getMimeEncoder().encodeToString(trusted.getEncoded());
        String pem = "-----BEGIN CERTIFICATE-----\n" + encoded + "\n-----END CERTIFICATE-----\n";
        String actualPin = LocalView.digest(trusted.getPublicKey().getEncoded());
        String expectedPin = wrongPin ? "0".repeat(64) : actualPin;
        var owner = Executors.newSingleThreadExecutor();
        try (SSLServerSocket listener = (SSLServerSocket) server.getServerSocketFactory()
                .createServerSocket(0, 1, route)) {
            listener.setSoTimeout(10_000);
            var request = owner.submit(() -> {
                StringBuilder headers = new StringBuilder();
                try (var socket = listener.accept()) {
                    socket.setSoTimeout(5000);
                    var input = new java.io.BufferedReader(new java.io.InputStreamReader(
                            socket.getInputStream(), java.nio.charset.StandardCharsets.US_ASCII));
                    for (String line; (line = input.readLine()) != null && !line.isEmpty();) {
                        headers.append(line).append('\n');
                    }
                    if (!headers.isEmpty()) {
                        socket.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n"
                                + "Connection: close\r\n\r\n{}").getBytes(java.nio.charset.StandardCharsets.US_ASCII));
                    }
                    return headers.toString();
                } catch (SSLHandshakeException | java.net.SocketException refused) {
                    if (allowed) throw refused;
                    return headers.toString();
                }
            });
            var anchor = new DeliveryProtocol.Bootstrap("fixture", "group", "server",
                    "https://" + original + ":" + listener.getLocalPort(), pem, actualPin,
                    leaf.getPublicKey(), 0, Long.MAX_VALUE);
            var pin = maintenance ? NativeTransport.PeerPin.issuer(expectedPin)
                    : NativeTransport.PeerPin.leaf(expectedPin);
            var candidate = routed ? new NativeTransport(anchor, url -> (HttpsURLConnection)
                    url.openConnection(Proxy.NO_PROXY), route, pin) : new NativeTransport(anchor);
            String fixtureCredential = "a".repeat(64);
            java.util.concurrent.Callable<Integer> attempt = () -> maintenance
                    ? maintenanceStatus(anchor, route, listener.getLocalPort(), pin, fixtureCredential)
                    : diagnostics ? candidate.diagnosticCall(fixtureCredential, new byte[]{'{', '}'}, pin).status()
                    : candidate.call("/api/v2/group/trust", fixtureCredential, null, 10, null).status();
            if (allowed) {
                assertEquals(200, attempt.call().intValue());
                String received = request.get(10, TimeUnit.SECONDS);
                assertTrue(received.contains("Authorization: Bearer " + fixtureCredential));
                if (diagnostics) assertTrue(received.startsWith("POST /api/v2/client/diagnostics "));
                if (maintenance) {
                    assertTrue(received.startsWith("GET /api/health "));
                    assertTrue(received.contains("Host: " + original + ":" + listener.getLocalPort()));
                }
            } else {
                assertThrows(SSLHandshakeException.class, attempt::call);
                assertEquals("HTTP credentials reached the candidate", "", request.get(10, TimeUnit.SECONDS));
            }
        } finally {
            owner.shutdownNow();
        }
    }

    private static int maintenanceStatus(DeliveryProtocol.Bootstrap anchor, InetAddress route, int port,
                                         NativeTransport.PeerPin pin, String credential) throws Exception {
        try (var relay = new MaintenanceTunnel(new java.net.URI(anchor.origin()).getAuthority(),
                () -> new java.net.Socket(route, port))) {
            var connection = (HttpsURLConnection) new java.net.URI(anchor.origin() + "/api/health")
                    .toURL().openConnection(relay.proxy());
            connection.setSSLSocketFactory(NativeTransport.maintenanceRouteSockets(anchor.origin(), anchor.ca(), pin));
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(5000);
            connection.setRequestProperty("Authorization", "Bearer " + credential);
            try {
                return connection.getResponseCode();
            } finally {
                connection.disconnect();
            }
        }
    }

    @Test public void candidateIpCertificateAndCorrectPinStillRefuseBeforeHttp() throws Exception {
        exchange("127.0.0.1", false, false, true, false, false);
    }

    @Test public void originalIpCertificateAndUnrelatedPinRefuseBeforeHttp() throws Exception {
        exchange("127.0.0.2", true, false, true, false, false);
    }

    @Test public void originalIpCertificateAndCorrectPinAllowTheNewRoute() throws Exception {
        exchange("127.0.0.2", false, true, true, false, false);
    }

    @Test public void diagnosticsPostOverTheVerifiedAlternateRoute() throws Exception {
        exchange("127.0.0.2", false, true, true, true, false);
    }

    @Test public void diagnosticDirectTransportRefusesWrongPinBeforeHttp() throws Exception {
        exchange("127.0.0.1", true, false, false, true, false);
    }

    @Test public void maintenanceTunnelPreservesOriginalHostAndStrictTls() throws Exception {
        exchange("127.0.0.2", false, true, true, false, true);
    }

    @Test public void maintenanceTunnelRefusesAlternativeIpCertificateBeforeHttp() throws Exception {
        exchange("127.0.0.1", false, false, true, false, true);
    }

    @Test public void maintenanceTunnelRefusesUntrustedPeerBeforeHttp() throws Exception {
        exchange("127.0.0.2", true, false, true, false, true);
    }
}
