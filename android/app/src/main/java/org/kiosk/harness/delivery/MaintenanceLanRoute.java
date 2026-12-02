package org.kiosk.harness.delivery;

import android.content.Context;
import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.net.Socket;
import java.net.URI;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;
import org.kiosk.harness.discovery.AndroidLanDiscovery;

/** A route for one joined HTTPS origin, constructed only after native Content trust. */
public final class MaintenanceLanRoute implements AutoCloseable {
    private static final int CONNECT_MS = 2500;
    private final String origin;
    private final SSLSocketFactory sockets;
    private final MaintenanceTunnel tunnel;

    static URI cohosted(String content, String maintenance) throws Exception {
        if (!LanReconnect.eligibleOrigin(content) || !LanReconnect.eligibleOrigin(maintenance)) return null;
        URI contentUri = URI.create(content);
        URI target = URI.create(maintenance);
        var host = InetAddress.getByName(target.getHost());
        if (!contentUri.getHost().equals(target.getHost()) || host.isLinkLocalAddress()
                || host.getAddress()[0] == 0 || (host.getAddress()[0] & 255) >= 240
                || !"https".equals(target.getScheme()) || target.getPort() < 1
                || target.getPort() > 65535 || !maintenance.equals("https://" + target.getAuthority())
                || target.getRawUserInfo() != null) return null;
        return target;
    }

    static MaintenanceLanRoute open(Context context, URI identity, String ca, String address,
                                    NativeTransport.PeerPin pin) throws Exception {
        if (!LanReconnect.literalIPv4(address) || address.equals(identity.getHost())
                || pin.issuerSha256() == null) throw new IOException("maintenance_route_refused");
        Inet4Address peer = (Inet4Address) InetAddress.getByName(address);
        var lan = AndroidLanDiscovery.active(context);
        MaintenanceTunnel.Upstream upstream = () -> connect(context, lan, peer, identity.getPort());
        SSLSocketFactory sockets = NativeTransport.maintenanceRouteSockets(identity.toString(), ca, pin);
        // The saved Maintenance CA, original IP SAN and signed Content issuer all
        // need to hold before setting up the route. No HTTP or credentials are sent.
        try (Socket tcp = upstream.open();
                SSLSocket tls = (SSLSocket) sockets.createSocket(tcp, identity.getHost(), identity.getPort(), true)) {
            tls.setSoTimeout(CONNECT_MS);
            tls.startHandshake();
        }
        return new MaintenanceLanRoute(identity.toString(), sockets,
                new MaintenanceTunnel(identity.getAuthority(), upstream));
    }

    private MaintenanceLanRoute(String origin, SSLSocketFactory sockets, MaintenanceTunnel tunnel) {
        this.origin = origin;
        this.sockets = sockets;
        this.tunnel = tunnel;
    }

    private static Socket connect(Context context, AndroidLanDiscovery.Lan saved, Inet4Address peer,
                                  int port) throws IOException {
        AndroidLanDiscovery.Lan current;
        try {
            current = AndroidLanDiscovery.active(context);
        } catch (Exception unavailable) {
            throw new IOException("maintenance_route_unavailable");
        }
        if (!saved.network().equals(current.network()) || !saved.address().equals(current.address())
                || !current.includesPeer(peer) || (peer.getAddress()[0] & 255) >= 240
                || peer.getAddress()[0] == 0) throw new IOException("maintenance_route_unavailable");
        Socket socket = current.network().getSocketFactory().createSocket();
        try {
            socket.bind(new InetSocketAddress(current.address(), 0));
            socket.connect(new InetSocketAddress(peer, port), CONNECT_MS);
            return socket;
        } catch (IOException | RuntimeException unavailable) {
            try { socket.close(); } catch (IOException ignored) { }
            throw new IOException("maintenance_route_unavailable", unavailable);
        }
    }

    private void requireOrigin(String target) throws IOException {
        if (!origin.equals(target)) throw new IOException("maintenance_route_origin_refused");
    }

    public Proxy proxy(String target) throws IOException {
        requireOrigin(target);
        return tunnel.proxy();
    }

    public SSLSocketFactory sockets(String target) throws IOException {
        requireOrigin(target);
        return sockets;
    }

    @Override public void close() {
        tunnel.close();
    }
}
