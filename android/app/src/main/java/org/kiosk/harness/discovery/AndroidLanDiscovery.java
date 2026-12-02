package org.kiosk.harness.discovery;

import android.content.Context;
import android.net.*;
import java.net.*;
import java.nio.ByteBuffer;

/** Bind both platform Network and one explicit IPv4 source; never change process routing. */
public final class AndroidLanDiscovery {
    public record Lan(Network network,Inet4Address address,int prefixLength,String description) {
        public boolean includesPeer(Inet4Address peer) {
            return samePrefix(address, peer, prefixLength) && !address.equals(peer) && !peer.isAnyLocalAddress()
                    && !peer.isLoopbackAddress() && !peer.isLinkLocalAddress() && !peer.isMulticastAddress();
        }
        public DatagramSocket open()throws Exception {
            DatagramSocket s=new DatagramSocket(null);
            try{network.bindSocket(s);s.bind(new InetSocketAddress(address,0));return s;}catch(Exception failure){s.close();throw failure;}
        }
    }

    static boolean samePrefix(Inet4Address source, Inet4Address peer, int prefixLength) {
        int sourceAddress = ByteBuffer.wrap(source.getAddress()).getInt();
        int peerAddress = ByteBuffer.wrap(peer.getAddress()).getInt();
        return prefixLength == 0 || (sourceAddress ^ peerAddress) >>> (32 - prefixLength) == 0;
    }

    public static Lan active(Context context)throws Exception {
        ConnectivityManager cm=context.getSystemService(ConnectivityManager.class);Network network=cm.getActiveNetwork();
        NetworkCapabilities caps=cm.getNetworkCapabilities(network);LinkProperties link=cm.getLinkProperties(network);
        if(caps==null||link==null||caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)||(!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)&&!caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)))throw new java.io.IOException("active_wifi_or_ethernet_required");
        LinkAddress selected=null;
        for(LinkAddress a:link.getLinkAddresses())if(a.getAddress() instanceof Inet4Address&&!a.getAddress().isLoopbackAddress()&&!a.getAddress().isLinkLocalAddress()){
            if(selected!=null)throw new java.io.IOException("ambiguous_lan_ipv4");selected=a;
        }
        if(selected==null)throw new java.io.IOException("lan_ipv4_required");
        Inet4Address source = (Inet4Address) selected.getAddress();
        return new Lan(network,source,selected.getPrefixLength(),(caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)?"Wi-Fi ":"Ethernet ")+link.getInterfaceName()+" / "+source.getHostAddress());
    }
}
