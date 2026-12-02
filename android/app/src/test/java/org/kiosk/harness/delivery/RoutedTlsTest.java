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
import java.util.Base64;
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

    private KeyStore fixture(String address) throws Exception {
        Path file = temporary.getRoot().toPath().resolve("fixture-" + address + ".p12");
        Path bin = Path.of(System.getProperty("java.home"), "bin");
        Path keytool = bin.resolve(Files.isRegularFile(bin.resolve("keytool.exe")) ? "keytool.exe" : "keytool");
        Process task = new ProcessBuilder(keytool.toString(), "-genkeypair", "-alias", "test",
                "-dname", "CN=Disposable Android transport test", "-keyalg", "RSA", "-keysize", "2048",
                "-ext", "bc=ca:true", "-ext", "san=ip:" + address, "-validity", "1", "-storetype", "PKCS12",
                "-keystore", file.toString(), "-storepass", new String(FIXTURE_PASSWORD))
                .redirectErrorStream(true).start();
        if (!task.waitFor(15, TimeUnit.SECONDS)) {
            task.destroyForcibly();
            fail("keytool fixture timed out");
        }
        assertEquals(new String(task.getInputStream().readAllBytes()), 0, task.exitValue());
        KeyStore store = KeyStore.getInstance("PKCS12");
        try (InputStream input = Files.newInputStream(file)) {
            store.load(input, FIXTURE_PASSWORD);
        }
        return store;
    }

    private void exchange(String certificateAddress, boolean wrongPin, boolean allowed,
                          boolean routed, boolean diagnostics) throws Exception {
        String original = routed ? "127.0.0.2" : "127.0.0.1";
        Inet4Address route = (Inet4Address) InetAddress.getByName("127.0.0.1");
        KeyStore store = fixture(certificateAddress);
        var keyManagers = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        keyManagers.init(store, FIXTURE_PASSWORD);
        SSLContext server = SSLContext.getInstance("TLS");
        server.init(keyManagers.getKeyManagers(), null, null);

        Certificate leaf = store.getCertificate("test");
        String encoded = Base64.getMimeEncoder().encodeToString(leaf.getEncoded());
        String pem = "-----BEGIN CERTIFICATE-----\n" + encoded + "\n-----END CERTIFICATE-----\n";
        String actualPin = LocalView.digest(leaf.getPublicKey().getEncoded());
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
            var pin = NativeTransport.PeerPin.leaf(expectedPin);
            var candidate = routed ? new NativeTransport(anchor, url -> (HttpsURLConnection)
                    url.openConnection(Proxy.NO_PROXY), route, pin) : new NativeTransport(anchor);
            String fixtureCredential = "a".repeat(64);
            java.util.concurrent.Callable<NativeTransport.Response> attempt = () -> diagnostics
                    ? candidate.diagnosticCall(fixtureCredential, new byte[]{'{', '}'}, pin)
                    : candidate.call("/api/v2/group/trust", fixtureCredential, null, 10, null);
            if (allowed) {
                var response = attempt.call();
                assertEquals(200, response.status());
                String received = request.get(10, TimeUnit.SECONDS);
                assertTrue(received.contains("Authorization: Bearer " + fixtureCredential));
                if (diagnostics) assertTrue(received.startsWith("POST /api/v2/client/diagnostics "));
            } else {
                assertThrows(SSLHandshakeException.class, attempt::call);
                assertEquals("HTTP credentials reached the candidate", "", request.get(10, TimeUnit.SECONDS));
            }
        } finally {
            owner.shutdownNow();
        }
    }

    @Test public void candidateIpCertificateAndCorrectPinStillRefuseBeforeHttp() throws Exception {
        exchange("127.0.0.1", false, false, true, false);
    }

    @Test public void originalIpCertificateAndUnrelatedPinRefuseBeforeHttp() throws Exception {
        exchange("127.0.0.2", true, false, true, false);
    }

    @Test public void originalIpCertificateAndCorrectPinAllowTheNewRoute() throws Exception {
        exchange("127.0.0.2", false, true, true, false);
    }

    @Test public void diagnosticsPostOverTheVerifiedAlternateRoute() throws Exception {
        exchange("127.0.0.2", false, true, true, true);
    }

    @Test public void diagnosticDirectTransportRefusesWrongPinBeforeHttp() throws Exception {
        exchange("127.0.0.1", true, false, false, true);
    }
}
