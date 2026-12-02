package org.kiosk.harness.delivery;

import static org.junit.Assert.*;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.Test;

public class MaintenanceTunnelTest {
    private static final String ORIGINAL = "192.168.11.20:30153";

    @Test public void restrictsAlternateRouteToJoinedCohostedLiteralIp() throws Exception {
        assertEquals(ORIGINAL, MaintenanceLanRoute.cohosted(
                "https://192.168.11.20:30143", "https://" + ORIGINAL).getAuthority());
        assertNull(MaintenanceLanRoute.cohosted("https://192.168.11.21:30143", "https://" + ORIGINAL));
        assertNull(MaintenanceLanRoute.cohosted("https://192.168.11.20:30143", "https://" + ORIGINAL + "/"));
        assertNull(MaintenanceLanRoute.cohosted("https://192.168.11.20:30143", "http://" + ORIGINAL));
        assertNull(MaintenanceLanRoute.cohosted("https://kiosk.invalid:30143", "https://kiosk.invalid:30153"));
        assertNull(MaintenanceLanRoute.cohosted("https://127.0.0.2:30143", "https://127.0.0.2:30153"));
        assertNull(MaintenanceLanRoute.cohosted("https://169.254.2.3:30143", "https://169.254.2.3:30153"));
        assertNull(MaintenanceLanRoute.cohosted("https://255.255.255.255:30143", "https://255.255.255.255:30153"));
    }

    @Test public void refusesEveryOtherMethodAuthorityAndHttpBodyWithoutAnUpstreamSocket() throws Exception {
        var attempts = new AtomicInteger();
        try (var tunnel = new MaintenanceTunnel(ORIGINAL, () -> {
            attempts.incrementAndGet();
            throw new IOException("fixture_route_offline");
        })) {
            for (String request : new String[]{
                    "GET https://" + ORIGINAL + "/ HTTP/1.1",
                    "CONNECT 192.168.11.20:30143 HTTP/1.1",
                    "CONNECT 192.168.11.21:30153 HTTP/1.1",
                    "CONNECT " + ORIGINAL + " HTTP/1.1\r\nHost: foreign.invalid",
                    "CONNECT " + ORIGINAL + " HTTP/1.1\r\nContent-Length: 1",
                    "CONNECT " + ORIGINAL + " HTTP/1.1\r\nTransfer-Encoding: chunked",
                    "CONNECT " + ORIGINAL + " HTTP/1.1\r\nBadHeader: " + "x".repeat(4096)}) {
                assertTrue(exchange(tunnel, request).startsWith("HTTP/1.1 403"));
            }
            assertEquals(0, attempts.get());
            assertTrue(exchange(tunnel, "CONNECT " + ORIGINAL + " HTTP/1.1\r\nHost: " + ORIGINAL)
                    .startsWith("HTTP/1.1 502"));
            assertEquals(1, attempts.get());
        }
    }

    @Test public void closingRejectsNewConnectionsAndClosesAcceptedSockets() throws Exception {
        try (var tunnel = new MaintenanceTunnel(ORIGINAL, () -> { throw new IOException("unexpected_upstream"); });
                var accepted = new Socket()) {
            var local = (InetSocketAddress) tunnel.proxy().address();
            assertTrue(local.getAddress().isLoopbackAddress());
            accepted.connect(local, 2000);
            accepted.setSoTimeout(2000);
            tunnel.close();
            try {
                assertEquals(-1, accepted.getInputStream().read());
            } catch (java.net.SocketException disconnected) {
                // Reset is also valid when the listener closes before accepting this socket.
            }
            try (var late = new Socket()) {
                assertThrows(IOException.class, () -> late.connect(local, 2000));
            }
        }
    }

    private static String exchange(MaintenanceTunnel tunnel, String request) throws IOException {
        try (var socket = new Socket()) {
            socket.connect(tunnel.proxy().address(), 2000);
            socket.setSoTimeout(2000);
            socket.getOutputStream().write((request + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
            return new String(socket.getInputStream().readAllBytes(), StandardCharsets.US_ASCII);
        }
    }
}
