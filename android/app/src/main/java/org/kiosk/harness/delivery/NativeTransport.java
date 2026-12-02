package org.kiosk.harness.delivery;

import java.io.*;
import java.net.*;
import java.security.*;
import java.security.cert.*;
import javax.net.ssl.*;
import org.kiosk.harness.core.LocalView;

/** One bootstrap origin, bootstrap CA only, platform hostname validation, no redirects/cookies. */
public final class NativeTransport implements DeliveryIO.Wire {
    /** Bounded reply; both peer identities are reported so the caller pins exactly the one its trust model uses. */
    public record Response(int status,byte[] body,String leafSha256,String issuerSha256,String retryAfter){
        public Response(int status,byte[] body,String leaf,String issuer){this(status,body,leaf,issuer,null);}
    }
    /**
     * Expected peer identity for one request. Exactly one pin is set: legacy v1 pins the serving leaf
     * SPKI, v2 pins the intermediate issuer SPKI so a legitimate leaf rotation needs no re-enrollment.
     */
    public record PeerPin(String leafSha256,String issuerSha256){
        public static PeerPin leaf(String value){return value!=null&&value.matches("[a-f0-9]{64}")?new PeerPin(value,null):null;}
        public static PeerPin issuer(String value){return value!=null&&value.matches("[a-f0-9]{64}")?new PeerPin(null,value):null;}
        void require(String leaf,String issuer)throws Exception {
            DeliveryProtocol.need(leafSha256!=null||issuerSha256!=null);
            if(leafSha256!=null)DeliveryProtocol.need(leafSha256.equals(leaf));
            if(issuerSha256!=null)DeliveryProtocol.need(issuerSha256.equals(issuer));
        }
    }
    private final DeliveryProtocol.Bootstrap bootstrap;
    private final SSLSocketFactory sockets;
    private final Inet4Address route;
    private final PeerPin routePin;
    private final URL identity;
    private final String origin;
    interface Connections {HttpsURLConnection open(URL url)throws Exception;}
    private final Connections connections;
    public NativeTransport(DeliveryProtocol.Bootstrap b)throws Exception {
        this(b, (PeerPin) null);
    }
    NativeTransport(DeliveryProtocol.Bootstrap b, PeerPin pin) throws Exception {
        this(b, url -> (HttpsURLConnection) url.openConnection(Proxy.NO_PROXY), null, pin);
    }
    NativeTransport(DeliveryProtocol.Bootstrap b, Connections connections) throws Exception {
        this(b, connections, null, null);
    }
    NativeTransport(DeliveryProtocol.Bootstrap b, Connections connections,
                    Inet4Address route, PeerPin routePin) throws Exception {
        this(b, b.origin(), b.ca(), connections, route, routePin, null);
    }

    /** Independent software endpoint, with the leaf pin enforced before HTTP credentials. */
    static NativeTransport software(String origin, String ca, PeerPin pin) throws Exception {
        URI endpoint = new URI(origin);
        DeliveryProtocol.need("https".equals(endpoint.getScheme()) && endpoint.getHost()!=null
                && endpoint.getPort()>0 && endpoint.getPort()<=65535 && endpoint.getRawUserInfo()==null
                && endpoint.getRawPath().isEmpty() && endpoint.getRawQuery()==null
                && endpoint.getRawFragment()==null && pin!=null);
        return new NativeTransport(null, origin, ca,
                url -> (HttpsURLConnection) url.openConnection(Proxy.NO_PROXY), null, null, pin);
    }

    static SSLSocketFactory maintenanceRouteSockets(String origin, String ca, PeerPin pin) throws Exception {
        return new NativeTransport(null, origin, ca, null, null, pin, null).sockets;
    }

    private NativeTransport(DeliveryProtocol.Bootstrap b, String origin, String ca,
                            Connections connections, Inet4Address route,
                            PeerPin routePin, PeerPin handshakePin) throws Exception {
        this.connections = connections;
        this.route = route;
        this.routePin = routePin;
        this.origin = origin;
        identity = new URL(origin);
        bootstrap=b;KeyStore ks=KeyStore.getInstance(KeyStore.getDefaultType());ks.load(null);
        var certs=CertificateFactory.getInstance("X.509").generateCertificates(new ByteArrayInputStream(ca.getBytes(java.nio.charset.StandardCharsets.US_ASCII)));
        DeliveryProtocol.need(certs.size()==1);ks.setCertificateEntry("bootstrap",certs.iterator().next());
        TrustManagerFactory tm=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());tm.init(ks);
        TrustManager[] managers = tm.getTrustManagers();
        DeliveryProtocol.need(route == null || routePin != null);
        if (routePin != null) {
            DeliveryProtocol.need(LanReconnect.literalIPv4(identity.getHost()) && managers.length == 1
                    && managers[0] instanceof X509TrustManager);
            managers = new TrustManager[]{new RoutedTls((X509TrustManager) managers[0], identity.getHost(), routePin)};
        }
        if (handshakePin != null) {
            DeliveryProtocol.need(managers.length==1 && managers[0] instanceof X509TrustManager);
            X509TrustManager authority=(X509TrustManager) managers[0];
            managers=new TrustManager[]{new X509TrustManager() {
                @Override public void checkServerTrusted(X509Certificate[] chain,String type) throws CertificateException {
                    authority.checkServerTrusted(chain,type);
                    try {
                        String[] peers=peerIdentities(chain);
                        handshakePin.require(peers[0],peers[1]);
                    } catch(Exception refusal) {
                        throw new CertificateException("software_tls_pin_refused",refusal);
                    }
                }
                @Override public void checkClientTrusted(X509Certificate[] chain,String type) throws CertificateException {
                    authority.checkClientTrusted(chain,type);
                }
                @Override public X509Certificate[] getAcceptedIssuers(){return authority.getAcceptedIssuers();}
            }};
        }
        SSLContext ssl=SSLContext.getInstance("TLS");ssl.init(null,managers,null);sockets=ssl.getSocketFactory();
    }

    boolean usesSavedPin() { return routePin != null; }

    NativeTransport withRoutePin(PeerPin pin) throws Exception {
        return pin.equals(routePin) ? this : new NativeTransport(bootstrap, connections, route, pin);
    }

    Response diagnosticCall(String secret, byte[] payload, PeerPin pin) throws Exception {
        DeliveryProtocol.need(pin != null);
        var verified = route != null ? withRoutePin(pin) : new NativeTransport(bootstrap,
                origin, bootstrap.ca(), connections, null, null, pin);
        return verified.call("/api/v2/client/diagnostics", secret, payload, 8192, pin);
    }

    private boolean verifyRoutedHostname(String ignored, SSLSession session) {
        try {
            return RoutedTls.matchesIp((X509Certificate) session.getPeerCertificates()[0], identity.getHost());
        } catch (CertificateException | SSLPeerUnverifiedException | RuntimeException invalid) {
            return false;
        }
    }
    private HttpsURLConnection connection(String path,String secret,byte[] body)throws Exception {
        DeliveryProtocol.need(path.startsWith("/")&&!path.startsWith("//")&&!path.contains("#")&&!path.contains("\\")&&!path.contains("\r")&&!path.contains("\n"));
        URL url = route == null ? new URL(origin+path)
                : new URL("https", route.getHostAddress(), identity.getPort(), path);
        HttpsURLConnection c=connections.open(url);
        try {
        c.setSSLSocketFactory(sockets);c.setInstanceFollowRedirects(false);c.setConnectTimeout(10000);c.setReadTimeout(10000);c.setUseCaches(false);
        if (route != null) {
            c.setHostnameVerifier(this::verifyRoutedHostname);
            c.setRequestProperty("Host", identity.getPort() == 443 ? identity.getHost() : identity.getAuthority());
            c.setConnectTimeout(2000);
        }
        c.setRequestProperty("Accept-Encoding","identity");
        if(secret!=null){DeliveryProtocol.need(secret.matches("[a-f0-9]{64}"));c.setRequestProperty("Authorization","Bearer "+secret);}
        if(body!=null){DeliveryProtocol.need(body.length<=2*1024*1024);c.setRequestMethod("POST");c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");c.setFixedLengthStreamingMode(body.length);try(OutputStream out=c.getOutputStream()){out.write(body);}}
        return c;
        }catch(Exception failure){c.disconnect();throw failure;}
    }
    private static String[] peers(HttpsURLConnection c)throws Exception{
        return peerIdentities(c.getServerCertificates());
    }
    static String[] peerIdentities(java.security.cert.Certificate[] chain) throws Exception {
        DeliveryProtocol.need(chain!=null&&chain.length>=1&&chain.length<=3);
        // The pinned issuer must be the certificate that actually signed the serving leaf, not just
        // "whatever came second" in the chain.
        String leaf=LocalView.digest(chain[0].getPublicKey().getEncoded()),issuer="";
        for(int i=1;i<chain.length;i++)try{
            chain[0].verify(chain[i].getPublicKey());
            issuer=LocalView.digest(chain[i].getPublicKey().getEncoded());
            break;
        }catch(Exception notTheSigner){}
        return new String[]{leaf,issuer};
    }
    public Response call(String path,String secret,byte[] body,int cap,PeerPin pin)throws Exception {
        HttpsURLConnection c=connection(path,secret,body);
        try {
            int status=c.getResponseCode();DeliveryProtocol.need(status<300||status>=400);String[] peers=peers(c);
            if(pin!=null)pin.require(peers[0],peers[1]);
            InputStream stream=status<400?c.getInputStream():c.getErrorStream();byte[] bytes=stream==null?new byte[0]:LocalView.readBounded(stream,cap);
            return new Response(status,bytes,peers[0],peers[1],c.getHeaderField("Retry-After"));
        }finally{c.disconnect();}
    }
    public InputStream artifact(String path,String secret,long size,PeerPin pin)throws IOException {
        HttpsURLConnection c=null;
        try {
            c=connection(path,secret,null);int status=c.getResponseCode();String[] peers=peers(c);
            DeliveryProtocol.need(status==200&&c.getContentLengthLong()==size);
            if(pin!=null)pin.require(peers[0],peers[1]);
            final HttpsURLConnection retained=c;
            return new FilterInputStream(c.getInputStream()){
                long count;
                private int observed(int n)throws IOException {if(n<0){if(count!=size)throw new IOException("artifact_short");}else {count+=n;if(count>size)throw new IOException("artifact_long");}return n;}
                @Override public int read()throws IOException {int n=in.read();observed(n<0?-1:1);return n;}
                @Override public int read(byte[] b,int off,int len)throws IOException{return observed(in.read(b,off,len));}
                @Override public void close()throws IOException {try{super.close();}finally{retained.disconnect();}}
            };
        }catch(Exception e){if(c!=null)c.disconnect();throw new IOException("artifact_refused");}
    }
    @Override public org.kiosk.harness.binding.ResumableCapture.Reply rangeArtifact(String path,String secret,long size,String sha256,long offset,PeerPin pin)throws Exception {
        DeliveryProtocol.need(offset>=0&&offset<size&&sha256.matches("[a-f0-9]{64}")||offset==0&&size==0&&sha256.matches("[a-f0-9]{64}"));
        HttpsURLConnection c=connection(path,secret,null);
        try {
            if(offset>0){c.setRequestProperty("Range","bytes="+offset+"-");c.setRequestProperty("If-Range","\""+sha256+"\"");}
            int status=c.getResponseCode();String[] peers=peers(c);DeliveryProtocol.need(status<300||status>=400);
            if(pin!=null)pin.require(peers[0],peers[1]);
            if(status==200||status==206)DeliveryProtocol.need("application/octet-stream".equals(c.getContentType())&&"bytes".equals(c.getHeaderField("Accept-Ranges")));
            InputStream raw=status<400?c.getInputStream():c.getErrorStream();final HttpsURLConnection retained=c;
            InputStream body=new FilterInputStream(raw==null?new ByteArrayInputStream(new byte[0]):raw){public void close()throws IOException{try{super.close();}finally{retained.disconnect();}}};
            return new org.kiosk.harness.binding.ResumableCapture.Reply(status,c.getContentLengthLong(),c.getHeaderField("ETag"),c.getHeaderField("Content-Range"),c.getContentEncoding(),c.getHeaderField("Retry-After"),body);
        }catch(Exception failure){c.disconnect();throw failure;}
    }
}
