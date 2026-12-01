package org.kiosk.harness.delivery;

import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.concurrent.atomic.AtomicReference;
import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import org.bouncycastle.crypto.CryptoException;
import org.bouncycastle.crypto.agreement.jpake.JPAKEParticipant;
import org.bouncycastle.crypto.agreement.jpake.JPAKEPrimeOrderGroups;
import org.bouncycastle.crypto.agreement.jpake.JPAKERound1Payload;
import org.bouncycastle.crypto.agreement.jpake.JPAKERound2Payload;
import org.bouncycastle.crypto.agreement.jpake.JPAKERound3Payload;
import org.junit.Test;
import static org.junit.Assert.*;

public class JoinPakeTest {
    private static final String CONTEXT = "cd".repeat(32);
    private static final String TARGET = "target:" + CONTEXT;
    private static final String APPROVER = "approver:" + CONTEXT;
    private static final String CODE = "K7XM";
    private static final String REQUEST = "11".repeat(16), DEVICE = "22".repeat(16);
    private static final byte[] NONCE = Base64.getDecoder().decode("AQIDBAUGBwgJCgsM");

    @Test public void exactCodeAndConfirmedPeerOpenAuthenticatedBundle() throws Exception {
        var fixture = exchange(CODE,CODE);
        fixture.approver.validateRound3PayloadReceived(round3(fixture.targetConfirmation),fixture.approverMaterial);
        byte[] expected = "approved profile".getBytes(StandardCharsets.US_ASCII);
        byte[] material = unsigned(fixture.approverMaterial);
        byte[] sealed = seal(expected,material,CONTEXT);
        assertArrayEquals(expected,fixture.target.open(fixture.approverConfirmation,NONCE,sealed));
        assertThrows(Exception.class,()->fixture.target.open(fixture.approverConfirmation,NONCE,sealed));
    }

    @Test public void wrongCodeNeverConfirms() throws Exception {
        var fixture = exchange("M7XM", CODE);
        assertThrows(CryptoException.class,
            ()->fixture.approver.validateRound3PayloadReceived(round3(fixture.targetConfirmation),fixture.approverMaterial));
        assertThrows(CryptoException.class,
            ()->fixture.target.open(fixture.approverConfirmation,NONCE,new byte[16]));
    }

    @Test public void doNotReuseAttemptAfterUnboundRound() throws Exception {
        var target = new JoinPake("target","approver",CONTEXT,CODE.toCharArray());
        assertTrue(target.begin().startsWith(TARGET+","));
        assertThrows(Exception.class,()->target.exchange("server:"+CONTEXT+",1,2,3,4,5,6","wrong"));
        assertThrows(Exception.class,target::begin);
        assertThrows(Exception.class,()->target.exchange(APPROVER+",1,2,3,4,5,6",APPROVER+",7,8,9"));
    }

    @Test public void rejectChangedCiphertextAfterAValidConfirmation() throws Exception {
        var fixture = exchange(CODE,CODE);
        byte[] sealed=seal("approved profile".getBytes(StandardCharsets.US_ASCII),
            unsigned(fixture.approverMaterial),CONTEXT);
        sealed[0]^=1;
        assertThrows(javax.crypto.AEADBadTagException.class,
            ()->fixture.target.open(fixture.approverConfirmation,NONCE,sealed));
    }

    @Test public void QRAndManualCodeHaveOneExactAsciiShape() {
        String shortQr = "KIOSK JOIN 2\n" + REQUEST + "\n07K7XM";
        assertTrue(JoinOnboarding.validScan(shortQr));
        assertFalse(JoinOnboarding.validScan(shortQr.replace(REQUEST, "a1")));
        assertFalse(JoinOnboarding.validScan(shortQr + "\n"));
        assertFalse(JoinOnboarding.validScan(shortQr.replace("07K7XM", "07 K7XM")));
        assertFalse(JoinOnboarding.validScan("kiosk-device-join:07K7XM"));
        assertTrue(JoinOnboarding.validCode("07K7XM"));
        assertTrue(JoinOnboarding.validCode("07 k7xm"));
        assertFalse(JoinOnboarding.validCode("7K7XM"));
        assertFalse(JoinOnboarding.validCode("07 I0O1"));
        assertFalse(JoinOnboarding.validCode("07  K7XM"));
        assertFalse(JoinOnboarding.validCode("07K7Xſ"));
        assertTrue(JoinOnboarding.validScan("kiosk-device-join:01234567890123"));
        assertTrue(JoinOnboarding.validCode("01234567890123"));
        assertFalse(JoinOnboarding.validScan("kiosk-device-join:01234567890123\n"));
        assertFalse(JoinOnboarding.validScan("kiosk-device-access:0123456789"));
        assertFalse(JoinOnboarding.validCode("0123-4567890123"));
        assertFalse(JoinOnboarding.validCode("０1234567890123"));
    }

    @Test public void targetDisplaysServerNumberAndLocalSecretAfterActivation() throws Exception {
        assertEquals(32, JoinOnboarding.ALPHABET.length());
        assertTrue(JoinOnboarding.validCode("07" + new String(JoinOnboarding.generateSecret())));
        String input = "{\"version\":2,\"state\":\"reserved\",\"locator\":\"07\","
            + "\"group\":\"example-group\",\"expires\":1060,\"interval\":3}";
        var booked = JoinOnboarding.reservation(parsed(input), 1000);
        assertEquals("07", booked.locator());
        String accepted = "{\"version\":2,\"state\":\"pending\",\"expires\":1060,\"interval\":3}";
        var code = new AtomicReference<JoinOnboarding.PendingCode>();
        assertEquals(1060, JoinOnboarding.announceArmed(parsed(accepted), REQUEST, booked,
            CODE.toCharArray(), 1000, () -> false, code::set));
        assertNotNull(code.get());
        assertEquals("07 K7XM", code.get().displayCode);
        assertEquals("KIOSK JOIN 2\n" + REQUEST + "\n07K7XM", code.get().qr);
        assertEquals(1060, code.get().expires);
        assertThrows(Exception.class, () -> JoinOnboarding.reservation(parsed(input.replace("\"07\"", "7")), 1000));
        assertThrows(Exception.class, () -> JoinOnboarding.reservation(parsed(input.replace("example-group", "other/group")), 1000));
    }

    @Test public void targetNeverDisplaysCodeForExpiredMalformedOrCancelledRequest() throws Exception {
        String accepted = "{\"version\":2,\"state\":\"pending\",\"expires\":1060,\"interval\":3}";
        var booked = new JoinOnboarding.Reservation("07", "example-group", 1060);
        char[] testCode = CODE.toCharArray();
        assertThrows(Exception.class, () -> JoinOnboarding.announceArmed(
            parsed(accepted), REQUEST, booked, testCode, 1060, () -> false, code -> fail("Expired code exposed")));
        assertThrows(Exception.class, () -> JoinOnboarding.announceArmed(
            parsed(accepted.replace("pending", "exchange")), REQUEST, booked, testCode,
            1000, () -> false, code -> fail("Unconfirmed code exposed")));
        assertThrows(Exception.class, () -> JoinOnboarding.announceArmed(
            parsed(accepted.replace("1060", "1061")), REQUEST, booked, testCode,
            1000, () -> false, code -> fail("Code exposed after reservation changed")));
        assertThrows(Exception.class, () -> JoinOnboarding.announceArmed(
            parsed(accepted), REQUEST, booked, testCode, 1000, () -> true, code -> fail("Cancelled code exposed")));
    }

    @Test public void exchangeContextBindsFullRequestDeviceAndGroup() {
        var booked = new JoinOnboarding.Reservation("07", "example-group", 1060);
        String context = JoinOnboarding.context(REQUEST, DEVICE, "Display 1", booked);
        assertEquals("06bd0089906c3ab77bb85549b9a4e26f5734fb8cc54d31e286d5337d3a758d29", context);
        assertNotEquals(context, JoinOnboarding.context("12".repeat(16), DEVICE, "Display 1", booked));
        assertNotEquals(context, JoinOnboarding.context(REQUEST, "13".repeat(16), "Display 1", booked));
        assertNotEquals(context, JoinOnboarding.context(REQUEST, DEVICE, "Display 1",
            new JoinOnboarding.Reservation("07", "other-group", 1060)));
    }

    @Test public void distinguishesOccupiedNumbersFromOtherRateLimits() {
        assertTrue(JoinOnboarding.slotsFull(bytes("{\"version\":1,\"error\":\"onboarding_slots_full\"}")));
        assertFalse(JoinOnboarding.slotsFull(bytes("{\"version\":1,\"error\":\"request_limit\"}")));
        assertFalse(JoinOnboarding.slotsFull(bytes("503")));
    }

    @Test public void legacyPakeSecretStillUsesEightDigits() throws Exception {
        var fixture = exchange("01234567", "01234567");
        fixture.approver.validateRound3PayloadReceived(round3(fixture.targetConfirmation), fixture.approverMaterial);
        assertThrows(Exception.class, () -> new JoinPake("target", "approver", CONTEXT, "K700".toCharArray()));
        assertThrows(Exception.class, () -> new JoinPake("target", "approver", CONTEXT, "K7XM5678".toCharArray()));
    }

    private static byte[] bytes(String value) { return value.getBytes(StandardCharsets.US_ASCII); }
    private static java.util.Map<String,Object> parsed(String value) throws Exception {
        return DeliveryProtocol.json(bytes(value), 256);
    }

    private record Exchange(JoinPake target,JPAKEParticipant approver,BigInteger approverMaterial,
                            String targetConfirmation,String approverConfirmation) {}

    private static Exchange exchange(String targetCode,String approverCode) throws Exception {
        var target = new JoinPake("target","approver",CONTEXT,targetCode.toCharArray());
        var approver = new JPAKEParticipant(APPROVER,approverCode.toCharArray(),JPAKEPrimeOrderGroups.NIST_3072);
        String[] inbound = target.begin().split(",");
        var first = approver.createRound1PayloadToSend();
        approver.validateRound1PayloadReceived(new JPAKERound1Payload(inbound[0],n(inbound[1]),n(inbound[2]),
            square(inbound,3),square(inbound,5)));
        var second = approver.createRound2PayloadToSend();
        var x = first.getKnowledgeProofForX1();
        var y = first.getKnowledgeProofForX2();
        var z = second.getKnowledgeProofForX2s();
        var targetFrames = target.exchange(String.join(",",APPROVER,first.getGx1().toString(),first.getGx2().toString(),
            x[0].toString(),x[1].toString(),y[0].toString(),y[1].toString()),
            String.join(",",APPROVER,second.getA().toString(),z[0].toString(),z[1].toString()));
        inbound = targetFrames.round2().split(",");
        approver.validateRound2PayloadReceived(new JPAKERound2Payload(inbound[0],n(inbound[1]),square(inbound,2)));
        BigInteger material = approver.calculateKeyingMaterial();
        var confirmed = approver.createRound3PayloadToSend(material);
        return new Exchange(target,approver,material,targetFrames.round3(),APPROVER+","+confirmed.getMacTag());
    }

    private static JPAKERound3Payload round3(String frame) {
        String[] value = frame.split(",");
        return new JPAKERound3Payload(value[0],n(value[1]));
    }

    private static BigInteger n(String value) { return new BigInteger(value); }
    private static BigInteger[] square(String[] values,int offset) {
        return new BigInteger[]{n(values[offset]),n(values[offset+1])};
    }
    private static byte[] unsigned(BigInteger value) {
        byte[] bytes = value.toByteArray();
        return bytes[0]==0 ? java.util.Arrays.copyOfRange(bytes,1,bytes.length) : bytes;
    }

    private static byte[] seal(byte[] message,byte[] material,String context) throws Exception {
        Mac mac=Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(java.util.HexFormat.of().parseHex(context),"HmacSHA256"));
        byte[] extracted=mac.doFinal(material);
        mac.init(new SecretKeySpec(extracted,"HmacSHA256"));
        mac.update("kiosk-onboarding-v1".getBytes(StandardCharsets.US_ASCII));
        byte[] key=mac.doFinal(new byte[]{1});
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,NONCE));
        cipher.updateAAD(context.getBytes(StandardCharsets.US_ASCII));
        return cipher.doFinal(message);
    }
}
