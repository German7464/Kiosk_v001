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

/** Each candidate, including a remembered hint, must belong to the current active LAN. */
final class LanReconnect implements DeliveryIO.Routes {
    private final Context context;

    LanReconnect(Context context) {
        this.context = context;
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

    @Override public List<String> discover(DeliveryProtocol.Bootstrap anchor) throws Exception {
        var lan = AndroidLanDiscovery.active(context);
        String original = new URL(anchor.origin()).getHost();
        try (var search = new DiscoverySearch()) {
            return search.routes(lan::open, anchor.origin(),
                    peer -> lan.includesPeer(peer) && !original.equals(peer.getHostAddress()))
                    .stream().map(InetAddress::getHostAddress)
                    .collect(java.util.stream.Collectors.toList());
        }
    }

    @Override public NativeTransport candidate(DeliveryProtocol.Bootstrap anchor, String address,
                                               NativeTransport.PeerPin pin) throws Exception {
        DeliveryProtocol.need(literalIPv4(address) && !new URL(anchor.origin()).getHost().equals(address));
        var peer = (Inet4Address) InetAddress.getByName(address);
        return new NativeTransport(anchor, url -> {
            var lan = AndroidLanDiscovery.active(context);
            DeliveryProtocol.need(lan.includesPeer(peer));
            return (HttpsURLConnection)lan.network().openConnection(url, Proxy.NO_PROXY);
        }, peer, pin);
    }
}
