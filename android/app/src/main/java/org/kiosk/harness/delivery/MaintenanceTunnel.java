package org.kiosk.harness.delivery;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

/** One local CONNECT authority, with no HTTP forwarding or TLS termination. */
final class MaintenanceTunnel implements AutoCloseable {
    private static final int CONNECT_LIMIT = 8;
    private static final int HEAD_LIMIT = 4096;
    private static final int HEAD_MS = 3000;
    private static final int IDLE_MS = 60000;
    private static final InetAddress LOOPBACK = loopback();
    private final ServerSocket listening = new ServerSocket();
    private final Semaphore slots = new Semaphore(CONNECT_LIMIT);
    private final Set<Socket> sockets = new HashSet<>();
    private final String authority;
    private final Upstream upstream;
    private boolean closed;

    interface Upstream {
        Socket open() throws IOException;
    }

    private static InetAddress loopback() {
        try {
            return InetAddress.getByAddress(new byte[]{127, 0, 0, 1});
        } catch (IOException impossible) {
            throw new AssertionError(impossible);
        }
    }

    MaintenanceTunnel(String authority, Upstream upstream) throws IOException {
        this.authority = authority;
        this.upstream = upstream;
        try {
            listening.bind(new InetSocketAddress(LOOPBACK, 0), CONNECT_LIMIT);
            start("maintenance-connect", this::accept);
        } catch (IOException | RuntimeException failure) {
            close();
            throw failure;
        }
    }

    Proxy proxy() {
        return new Proxy(Proxy.Type.HTTP, new InetSocketAddress(LOOPBACK, listening.getLocalPort()));
    }

    private static void start(String name, Runnable action) {
        Thread thread = new Thread(action, name);
        thread.setDaemon(true);
        thread.start();
    }

    private void accept() {
        try {
            while (!listening.isClosed()) {
                Socket client = listening.accept();
                if (!slots.tryAcquire()) {
                    closeSocket(client);
                } else if (retain(client)) {
                    start("maintenance-connect-in", () -> forward(client));
                } else {
                    slots.release();
                    closeSocket(client);
                }
            }
        } catch (IOException stopped) {
            close();
        }
    }

    private synchronized boolean retain(Socket socket) {
        return !closed && sockets.add(socket);
    }

    private void release(Socket socket) {
        if (socket == null) return;
        synchronized (this) { sockets.remove(socket); }
        closeSocket(socket);
    }

    private void forward(Socket client) {
        Socket server = null;
        try {
            InputStream input = new BufferedInputStream(client.getInputStream());
            OutputStream output = client.getOutputStream();
            if (!allow(client, input, authority)) {
                output.write("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"
                        .getBytes(StandardCharsets.US_ASCII));
                return;
            }
            try {
                server = upstream.open();
            } catch (IOException | RuntimeException unavailable) {
                output.write("HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n"
                        .getBytes(StandardCharsets.US_ASCII));
                return;
            }
            if (!retain(server)) return;
            server.setSoTimeout(IDLE_MS);
            client.setSoTimeout(IDLE_MS);
            output.write("HTTP/1.1 200 Connection Established\r\n\r\n"
                    .getBytes(StandardCharsets.US_ASCII));
            output.flush();
            final Socket destination = server;
            var outgoing = new CountDownLatch(1);
            start("maintenance-connect-out", () -> {
                try {
                    copy(destination.getInputStream(), output);
                    client.shutdownOutput();
                } catch (IOException disconnected) {
                    closeSocket(client);
                } finally {
                    outgoing.countDown();
                }
            });
            copy(input, server.getOutputStream());
            server.shutdownOutput();
            outgoing.await(IDLE_MS, TimeUnit.MILLISECONDS);
        } catch (InterruptedException stopped) {
            Thread.currentThread().interrupt();
        } catch (IOException disconnected) {
            // End an incomplete tunnel, including attempts that stall during admission.
        } finally {
            release(server);
            release(client);
            slots.release();
        }
    }

    private static boolean allow(Socket client, InputStream input, String authority) throws IOException {
        var head = new ByteArrayOutputStream();
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(HEAD_MS);
        int ending = 0;
        while (head.size() < HEAD_LIMIT) {
            long remaining = TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime());
            if (remaining <= 0) return false;
            client.setSoTimeout((int) remaining);
            int next = input.read();
            if (next < 0 || (next < 32 && next != '\r' && next != '\n' && next != '\t') || next > 126) return false;
            head.write(next);
            if (ending == 3 && next == '\n') {
                return validHead(head.toString(StandardCharsets.US_ASCII.name()), authority);
            }
            if (next == '\r') ending = ending == 2 ? 3 : 1;
            else ending = ending == 1 && next == '\n' ? 2 : 0;
        }
        return false;
    }

    private static boolean validHead(String head, String authority) {
        String[] lines = head.substring(0, head.length() - 4).split("\r\n");
        if (!lines[0].equals("CONNECT " + authority + " HTTP/1.1")
                && !lines[0].equals("CONNECT " + authority + " HTTP/1.0")) return false;
        for (int i = 1; i < lines.length; i++) {
            int colon = lines[i].indexOf(':');
            if (colon < 1 || !lines[i].substring(0, colon).matches("[a-zA-Z0-9!#$%&'*+.^_`|~-]+")) {
                return false;
            }
            String name = lines[i].substring(0, colon);
            if (name.equalsIgnoreCase("Host")) {
                String host = lines[i].substring(colon + 1).trim();
                if (!authority.equals(host) && !(host + ":443").equals(authority)) return false;
            }
            if (name.equalsIgnoreCase("Content-Length") || name.equalsIgnoreCase("Transfer-Encoding")) return false;
            if (lines[i].indexOf('\r') >= 0 || lines[i].indexOf('\n') >= 0) return false;
        }
        return true;
    }

    private static void copy(InputStream input, OutputStream output) throws IOException {
        byte[] buffer = new byte[16384];
        for (int count; (count = input.read(buffer)) != -1;) output.write(buffer, 0, count);
    }

    private static void closeSocket(Socket socket) {
        try { socket.close(); } catch (IOException ignored) { }
    }

    @Override public synchronized void close() {
        if (closed) return;
        closed = true;
        try { listening.close(); } catch (IOException ignored) { }
        for (Socket socket : sockets) closeSocket(socket);
        sockets.clear();
    }
}
