package org.kiosk.harness.discovery;

import java.net.*;
import java.util.*;
import java.util.function.Predicate;

/** One worker-owned socket, monotonic deadline, finite input and output budgets. */
public final class DiscoverySearch implements AutoCloseable {
    public interface SocketFactory { DatagramSocket open()throws Exception; }
    public record Received(String source,int port,String base64) {}
    public record Result(List<DiscoveryProtocol.Hint> hints,int sent,int inputs,long millis,boolean cancelled,String queryBase64,List<Received> received) {}
    private interface PacketHandler { boolean receive(DatagramPacket packet, byte[] bytes, String nonce); }
    private record Scan(int sent, int inputs, long millis, String queryBase64) {}
    private static final int ROUTE_LIMIT = 3;
    private volatile boolean cancelled;
    private DatagramSocket socket;
    private boolean started;
    public synchronized void close(){cancelled=true;if(socket!=null)socket.close();}
    private synchronized void own(DatagramSocket s)throws Exception{if(cancelled){s.close();throw new SocketException("cancelled");}socket=s;}

    public Result run(SocketFactory factory) throws Exception {
        var results = new DiscoveryProtocol.Results();
        List<Received> received = new ArrayList<>();
        Scan scan = scan(factory, (packet, bytes, nonce) -> {
            if (results.accept(bytes, nonce) != null) {
                received.add(new Received(packet.getAddress().getHostAddress(), packet.getPort(),
                        Base64.getEncoder().encodeToString(bytes)));
            }
            return false;
        });
        return new Result(results.hints(), scan.sent(), scan.inputs(), scan.millis(), cancelled,
                scan.queryBase64(), List.copyOf(received));
    }

    /** Candidates are reply sources for the saved origin, limited independently of the manual result list. */
    public List<Inet4Address> routes(SocketFactory factory, String trustedOrigin,
                                    Predicate<Inet4Address> localPeer) throws Exception {
        Set<Inet4Address> peers = new LinkedHashSet<>();
        scan(factory, (packet, bytes, nonce) -> {
            if (packet.getPort() == DiscoveryProtocol.PORT
                    && packet.getAddress() instanceof Inet4Address peer && localPeer.test(peer)) {
                try {
                    if (trustedOrigin.equals(DiscoveryProtocol.reply(bytes, nonce).origin())) peers.add(peer);
                } catch (Exception invalid) {
                    return false;
                }
            }
            return peers.size() >= ROUTE_LIMIT;
        });
        return cancelled ? List.of() : List.copyOf(peers);
    }

    private Scan scan(SocketFactory factory, PacketHandler handler) throws Exception {
        synchronized(this){if(started)throw new IllegalStateException("search_already_started");started=true;}
        // Leave 100ms of the contract's 3s budget for socket close/UI scheduling on real devices.
        long start = System.nanoTime(), end = start + 2_900_000_000L;
        int sent = 0, inputs = 0;
        String nonce = DiscoveryProtocol.nonce();
        byte[] query = DiscoveryProtocol.query(nonce);
        String encoded = Base64.getEncoder().encodeToString(query);

        if (cancelled) return new Scan(0, 0, 0, encoded);
        try (DatagramSocket s = factory.open()) {
            own(s);
            s.setBroadcast(true);
            byte[] buffer = new byte[DiscoveryProtocol.SIZE+1];
            while (!cancelled && inputs < DiscoveryProtocol.INPUTS) {
                long now = System.nanoTime();
                if (now >= end) break;
                if (sent < 3 && now >= start + sent * 1_000_000_000L) {
                    s.send(new DatagramPacket(query, query.length, InetAddress.getByName("255.255.255.255"),
                            DiscoveryProtocol.PORT));
                    sent++;
                }
                long next = sent < 3 ? Math.min(end, start + sent * 1_000_000_000L) : end;
                s.setSoTimeout((int) Math.max(1, Math.min(100, (next - System.nanoTime()) / 1_000_000L)));
                DatagramPacket packet = new DatagramPacket(buffer, buffer.length);
                try {
                    s.receive(packet);
                    if (cancelled || System.nanoTime() >= end) break;
                    inputs++;
                    byte[] bytes = Arrays.copyOfRange(packet.getData(), packet.getOffset(),
                            packet.getOffset() + packet.getLength());
                    if (handler.receive(packet, bytes, nonce)) break;
                } catch (SocketTimeoutException timeout) {
                    // Keep the same bounded search open for the next reply or send.
                }
            }
        } catch (SocketException closed) {
            if (!cancelled) throw closed;
        } finally {
            synchronized(this){socket=null;}
        }
        return new Scan(sent, inputs, (System.nanoTime()-start)/1_000_000L, encoded);
    }
}
