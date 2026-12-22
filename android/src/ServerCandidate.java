package org.screenaxis.client.lab;

import java.net.URI;
import java.util.Locale;

final class ServerCandidate {
    static final int DEFAULT_PORT = 5443;
    final String host;
    final int port;

    private ServerCandidate(String host, int port) {
        this.host = host;
        this.port = port;
    }

    static boolean validHost(String value) {
        if (value.isEmpty() || value.length() > 253 || !value.matches("[A-Za-z0-9.-]+")) return false;
        String[] parts = value.split("\\.", -1);
        if (value.matches("[0-9.]+")) {
            if (parts.length != 4) return false;
            for (String part : parts) {
                if (!part.matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(part) > 255) return false;
            }
            int first = Integer.parseInt(parts[0]);
            return first != 0 && first != 127 && first < 224;
        }
        for (String part : parts) {
            if (part.isEmpty() || part.length() > 63 || part.startsWith("-") || part.endsWith("-")) return false;
        }
        return !parts[parts.length - 1].matches("[0-9]+");
    }

    static ServerCandidate parse(String host, String port) {
        if (!validHost(host) || !port.matches("[1-9][0-9]{0,4}") || Integer.parseInt(port) > 65535) return null;
        return new ServerCandidate(host.toLowerCase(Locale.ROOT), Integer.parseInt(port));
    }

    URI httpsOrigin() {
        return URI.create("https://" + host + ":" + port);
    }
}
