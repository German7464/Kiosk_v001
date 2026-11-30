package org.kiosk.harness.delivery;

import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Collection;
import java.util.List;
import javax.net.ssl.X509TrustManager;

/** Keeps the bootstrap's literal IPv4 identity and saved pin inside the TLS handshake. */
final class RoutedTls implements X509TrustManager {
    private final X509TrustManager authority;
    private final String identity;
    private final NativeTransport.PeerPin pin;

    RoutedTls(X509TrustManager authority, String identity, NativeTransport.PeerPin pin) {
        this.authority = authority;
        this.identity = identity;
        this.pin = pin;
    }

    @Override public void checkServerTrusted(X509Certificate[] chain, String authType)
            throws CertificateException {
        authority.checkServerTrusted(chain, authType);
        if (chain == null || chain.length == 0 || !matchesIp(chain[0], identity)) {
            throw new CertificateException("bootstrap_ip_refused");
        }
        try {
            String[] peers = NativeTransport.peerIdentities(chain);
            pin.require(peers[0], peers[1]);
        } catch (Exception refusal) {
            throw new CertificateException("reconnect_pin_refused", refusal);
        }
    }

    static boolean matchesIp(X509Certificate leaf, String identity) throws CertificateException {
        Collection<List<?>> names = leaf.getSubjectAlternativeNames();
        if (names == null) return false;
        return names.stream().anyMatch(name -> name.size() >= 2
                && Integer.valueOf(7).equals(name.get(0)) && identity.equals(name.get(1)));
    }

    @Override public void checkClientTrusted(X509Certificate[] chain, String authType)
            throws CertificateException {
        authority.checkClientTrusted(chain, authType);
    }

    @Override public X509Certificate[] getAcceptedIssuers() {
        return authority.getAcceptedIssuers();
    }
}
