package org.screenaxis.client.lab;

public final class ServerCandidateTest {
    public static void main(String[] args) {
        for (String host : new String[]{"", "name:443", "https://name", "a@b", "host/path", "example..local",
                "127.0.0.1", "1.2.3", "0.0.0.0", "224.1.1.1", "1.2.03.4", "1.2.3.256", "-bad", "bad-", "a#frag"}) {
            if (ServerCandidate.parse(host, "443") != null) throw new AssertionError(host);
        }
        for (String port : new String[]{"0", "-1", "65536", "", "1.5", "0443", "a", "99999999999"}) {
            if (ServerCandidate.parse("host", port) != null) throw new AssertionError(port);
        }
        for (String host : new String[]{"screen.local", "lab-1", "192.0.2.45"}) {
            for (String port : new String[]{"1", "443", "65535"}) {
                ServerCandidate candidate = ServerCandidate.parse(host.toUpperCase(java.util.Locale.ROOT), port);
                if (!candidate.httpsOrigin().toString().equals("https://" + host + ":" + port)) throw new AssertionError(host);
            }
        }
        System.out.println("Server candidate validation passed");
    }
}
