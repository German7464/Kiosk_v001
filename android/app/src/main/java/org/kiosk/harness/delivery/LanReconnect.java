package org.kiosk.harness.delivery;

import android.content.Context;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.Proxy;
import java.net.URL;
import java.util.List;
import javax.net.ssl.HttpsURLConnection;
import org.kiosk.harness.discovery.AndroidLanDiscovery;
import org.kiosk.harness.discovery.DiscoverySearch;

/** Candidate routes are scoped to the active LAN and never written into enrollment state. */
final class LanReconnect {
    private final AndroidLanDiscovery.Lan lan;

    LanReconnect(Context context) throws Exception {
        lan = AndroidLanDiscovery.active(context);
    }

    static boolean literalIPv4(String host) {
        String[] octets = host.split("\\.", -1);
        if (octets.length != 4) return false;
        for (String octet : octets) {
            if (!octet.matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(octet) > 255) return false;
        }
        return true;
    }

    static boolean eligibleOrigin(String origin) throws Exception {
        String host = new URL(origin).getHost();
        if (!literalIPv4(host)) return false;
        InetAddress address = InetAddress.getByName(host); // Strict numeric IPv4 validated above.
        return !address.isAnyLocalAddress() && !address.isLoopbackAddress() && !address.isMulticastAddress();
    }

    List<Inet4Address> routes(DeliveryProtocol.Bootstrap anchor) throws Exception {
        String original = new URL(anchor.origin()).getHost();
        try (var search = new DiscoverySearch()) {
            return search.routes(lan::open, anchor.origin(),
                    peer -> lan.includesPeer(peer) && !original.equals(peer.getHostAddress()));
        }
    }

    NativeTransport candidate(DeliveryProtocol.Bootstrap anchor, Inet4Address peer,
                              NativeTransport.PeerPin pin) throws Exception {
        return new NativeTransport(anchor, url -> (HttpsURLConnection)
                lan.network().openConnection(url, Proxy.NO_PROXY), peer, pin);
    }
}
