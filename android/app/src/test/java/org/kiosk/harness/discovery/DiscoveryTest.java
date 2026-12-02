package org.kiosk.harness.discovery;

import org.junit.Test;
import static org.junit.Assert.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import org.kiosk.harness.delivery.DeliveryJson;

public class DiscoveryTest {
    private final String nonce="0123456789abcdef0123456789abcdef";
    private byte[] reply(String origin,String label){return DeliveryJson.encode(Map.of("protocol","kiosk-discovery-v1","type","reply","nonce",nonce,"origin",origin,"label",label)).getBytes(StandardCharsets.UTF_8);}
    private byte[] valid(){return reply("https://192.168.1.165:9443","PC1");}
    private void rejects(byte[] b){try{DiscoveryProtocol.reply(b,nonce);fail("must refuse");}catch(Exception expected){}}
    @Test public void exactQueryPaddingAndRandomNonce()throws Exception{
        Set<String> seen=new HashSet<>();for(int i=0;i<32;i++){String n=DiscoveryProtocol.nonce();assertTrue(n.matches("[a-f0-9]{32}"));assertTrue(seen.add(n));byte[] q=DiscoveryProtocol.query(n);assertEquals(512,q.length);int end=new String(q,StandardCharsets.UTF_8).indexOf('}')+1;for(int at=end;at<q.length;at++)assertEquals(32,q[at]);var m=DeliveryJson.object(DeliveryJson.parse(q,512));assertEquals(Set.of("protocol","type","nonce"),m.keySet());assertEquals(n,m.get("nonce"));}
        try{DiscoveryProtocol.query("BAD");fail();}catch(Exception expected){}
    }
    @Test public void strictSchemaUtf8NonceSizeAndTruncation()throws Exception{
        assertEquals("PC1",DiscoveryProtocol.reply(valid(),nonce).label());String s=new String(valid(),StandardCharsets.UTF_8);
        for(String bad:List.of(s.replace("{","{\"type\":\"reply\","),s.replace("\"reply\"","true"),s.replace("\"PC1\"","1"),s.replace("kiosk-discovery-v1","future"),s.replace(nonce,"ffffffffffffffffffffffffffffffff"),s.replace("{","{\"extra\":0,")))rejects(bad.getBytes(StandardCharsets.UTF_8));
        rejects(new byte[]{(byte)0xc3,0x28});rejects(new byte[513]);rejects(new byte[0]);for(int i=0;i<valid().length;i++)rejects(Arrays.copyOf(valid(),i));
        byte[] padded=Arrays.copyOf(valid(),512);Arrays.fill(padded,valid().length,512,(byte)' ');assertEquals("PC1",DiscoveryProtocol.reply(padded,nonce).label());
    }
    @Test public void exactHttpsOriginAndPlainLabel()throws Exception{
        for(String origin:List.of("http://x:443","https://x","https://x:443/","https://x:443?q=x","https://x:443#x","https://u@x:443","https://x:0","https://x:65536","https://x:0443","https://x:443\\evil"))rejects(reply(origin,"PC1"));
        for(String label:List.of("x\ny","x\u0000y","x\u007fy","x\u202ey","x\u2028y","x".repeat(65)))rejects(reply("https://x:443",label));
        assertEquals("<b>&PC1",DiscoveryProtocol.reply(reply("https://x:443","<b>&PC1"),nonce).label());assertNotNull(DiscoveryProtocol.reply(reply("https://x:443","😀".repeat(64)),nonce));
    }
    @Test public void printableLabelParity()throws Exception{
        // Python str.isprintable: ASCII space is the only allowed Zs; Unicode C/Z categories otherwise refused.
        for(String label:List.of("x\uE000y","x\u00A0y","x\u2003y","x\u2028y","x\u2029y","x\u0000y","x\u007fy","x\u202ey","x\u00ADy","x\u200By"))rejects(reply("https://x:443",label));
        for(String label:List.of("PC1 events","Пример","café","😀","日本語"))assertEquals(label,DiscoveryProtocol.reply(reply("https://x:443",label),nonce).label());
        assertTrue(DiscoveryProtocol.printable("a b"));
        assertFalse(DiscoveryProtocol.printable("a\u00A0b"));assertFalse(DiscoveryProtocol.printable("a\uE000b"));
    }
    @Test public void dedupResultAndInputCaps(){
        var r=new DiscoveryProtocol.Results();for(int i=0;i<100;i++)r.accept(reply("https://host"+i+":443","label"),nonce);assertEquals(32,r.hints().size());
        assertNull(r.accept(valid(),nonce));while(!r.full())r.accept(new byte[513],nonce);assertEquals(256,r.inputs());assertNull(r.accept(valid(),nonce));assertEquals(256,r.inputs());
        var stale=new DiscoveryProtocol.Results();assertNull(stale.accept(valid(),"ffffffffffffffffffffffffffffffff"));assertTrue(stale.hints().isEmpty());
        var dup=new DiscoveryProtocol.Results();assertNotNull(dup.accept(valid(),nonce));assertNull(dup.accept(valid(),nonce));assertEquals(1,dup.hints().size());
    }
    static class FakeSocket extends DatagramSocket {
        int sends,receives,timeout;boolean released,flood;String nonce;byte[] lastQuery;
        FakeSocket(boolean flood)throws Exception{super((SocketAddress)null);this.flood=flood;}
        @Override public void setBroadcast(boolean b){}
        @Override public void setSoTimeout(int n){timeout=n;}
        @Override public void send(DatagramPacket p){assertEquals(47751,p.getPort());assertEquals("255.255.255.255",p.getAddress().getHostAddress());assertEquals(512,p.getLength());if(lastQuery!=null)assertArrayEquals(lastQuery,p.getData());lastQuery=p.getData().clone();sends++;}
        @Override public synchronized void receive(DatagramPacket p)throws java.io.IOException {
            if(released)throw new SocketException("closed");receives++;
            if(flood){p.setLength(513);return;}
            try{wait(Math.max(1,timeout));}catch(InterruptedException e){Thread.currentThread().interrupt();}
            if(released)throw new SocketException("closed");throw new SocketTimeoutException();
        }
        @Override public synchronized void close(){released=true;super.close();notifyAll();}
    }
    @Test public void finiteDeadlineThreeBroadcastsAndSocketRelease()throws Exception{
        FakeSocket socket=new FakeSocket(false);var result=new DiscoverySearch().run(()->socket);assertEquals(3,result.sent());assertTrue(result.millis()>=2800&&result.millis()<3100);assertTrue(socket.released);assertTrue(result.hints().isEmpty());
    }
    @Test public void floodStopsAt256AndReleases()throws Exception{
        FakeSocket socket=new FakeSocket(true);var result=new DiscoverySearch().run(()->socket);assertEquals(256,result.inputs());assertEquals(256,socket.receives);assertEquals(1,result.sent());assertTrue(result.millis()<3000);assertTrue(socket.released);assertTrue(result.hints().isEmpty());
    }
    @Test public void matchesIpv4PrefixesWithoutWideningTheLanRoute() throws Exception {
        var source = (Inet4Address) InetAddress.getByName("192.168.10.32");
        var pair = (Inet4Address) InetAddress.getByName("192.168.10.33");
        var sameSubnet = (Inet4Address) InetAddress.getByName("192.168.10.99");
        var otherSubnet = (Inet4Address) InetAddress.getByName("192.168.11.33");
        assertTrue(AndroidLanDiscovery.samePrefix(source, otherSubnet, 0));
        assertTrue(AndroidLanDiscovery.samePrefix(source, sameSubnet, 24));
        assertFalse(AndroidLanDiscovery.samePrefix(source, otherSubnet, 24));
        assertTrue(AndroidLanDiscovery.samePrefix(source, pair, 31));
        assertFalse(AndroidLanDiscovery.samePrefix(source, sameSubnet, 31));
        assertTrue(AndroidLanDiscovery.samePrefix(source, source, 32));
        assertFalse(AndroidLanDiscovery.samePrefix(source, pair, 32));
    }
    @Test public void reconnectFiltersOriginNonceSourceAndCapsDistinctAddresses() throws Exception {
        String original = "https://192.168.1.165:9443";
        FakeSocket socket = new FakeSocket(false) {
            @Override public void receive(DatagramPacket packet) throws java.io.IOException {
                int number = receives++;
                int suffix = number <= 4 ? 10 + number : 9 + number;
                packet.setAddress(InetAddress.getByName("192.168.2." + suffix));
                packet.setPort(number == 1 ? 53 : DiscoveryProtocol.PORT);
                String activeNonce;
                try {
                    activeNonce = (String) DeliveryJson.object(DeliveryJson.parse(lastQuery, 512)).get("nonce");
                } catch (Exception invalid) {
                    throw new java.io.IOException(invalid);
                }
                String origin = number == 0 ? "https://not-enrolled:9443" : original;
                String text = new String(reply(origin, "hint"), StandardCharsets.UTF_8);
                packet.setData(text.replace(DiscoveryTest.this.nonce, number == 2 ? "0".repeat(32) : activeNonce)
                        .getBytes(StandardCharsets.UTF_8));
            }
        };
        var candidates = new DiscoverySearch().routes(() -> socket, original,
                peer -> !peer.getHostAddress().equals("192.168.2.13"));
        assertEquals(List.of(InetAddress.getByName("192.168.2.14"),
                InetAddress.getByName("192.168.2.15"), InetAddress.getByName("192.168.2.16")), candidates);
        assertEquals(8, socket.receives);
        assertTrue(socket.released);
    }
    @Test public void cancellationClosesBlockedSocketAndNoRestart()throws Exception{
        DiscoverySearch search=new DiscoverySearch();FakeSocket socket=new FakeSocket(false);ExecutorService worker=Executors.newSingleThreadExecutor();CountDownLatch opened=new CountDownLatch(1);
        try{var f=worker.submit(()->search.run(()->{opened.countDown();return socket;}));assertTrue(opened.await(1,TimeUnit.SECONDS));search.close();var result=f.get(1,TimeUnit.SECONDS);assertTrue(result.cancelled());assertTrue(socket.released);try{search.run(()->socket);fail();}catch(IllegalStateException expected){}}
        finally{search.close();worker.shutdownNow();}
        DiscoverySearch before=new DiscoverySearch();before.close();assertTrue(before.run(()->{throw new AssertionError("cancelled search must not open socket");}).cancelled());
    }
}
