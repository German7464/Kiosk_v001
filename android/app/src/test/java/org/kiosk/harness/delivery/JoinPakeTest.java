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
    private static final String CODE = "01825324";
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
        var fixture = exchange("91825324",CODE);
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
        assertTrue(JoinOnboarding.validScan("kiosk-device-join:01234567890123"));
        assertTrue(JoinOnboarding.validCode("01234567890123"));
        assertFalse(JoinOnboarding.validScan("kiosk-device-join:01234567890123\n"));
        assertFalse(JoinOnboarding.validScan("kiosk-device-access:0123456789"));
        assertFalse(JoinOnboarding.validCode("0123-4567890123"));
        assertFalse(JoinOnboarding.validCode("０1234567890123"));
    }

    @Test public void targetDisplaysExactlyTheLocallyGeneratedCodeAfterValidStart() throws Exception {
        assertTrue(JoinOnboarding.validCode(new String(JoinOnboarding.generateCode())));
        String accepted = "{\"version\":1,\"state\":\"pending\",\"expires\":1060,\"interval\":3}";
        var code = new AtomicReference<JoinOnboarding.PendingCode>();
        assertEquals(1060, JoinOnboarding.announceStarted(
            DeliveryProtocol.json(accepted.getBytes(StandardCharsets.US_ASCII),256),
            "01234567890123".toCharArray(),1000,()->false,code::set));
        assertNotNull(code.get());
        assertEquals("01234567890123",code.get().digits);
        assertEquals("kiosk-device-join:01234567890123",code.get().qr);
        assertEquals(1060,code.get().expires);
    }

    @Test public void targetNeverDisplaysCodeForExpiredMalformedOrCancelledStart() throws Exception {
        String accepted = "{\"version\":1,\"state\":\"pending\",\"expires\":1060,\"interval\":3}";
        var start = DeliveryProtocol.json(accepted.getBytes(StandardCharsets.US_ASCII),256);
        var rejected = DeliveryProtocol.json(accepted.replace("pending","exchange")
            .getBytes(StandardCharsets.US_ASCII),256);
        char[] testCode = "01234567890123".toCharArray();
        assertThrows(Exception.class,()->JoinOnboarding.announceStarted(
            start,testCode,1060,()->false,code->fail("Expired code exposed")));
        assertThrows(Exception.class,()->JoinOnboarding.announceStarted(
            rejected,testCode,1000,()->false,code->fail("Unconfirmed code exposed")));
        assertThrows(Exception.class,()->JoinOnboarding.announceStarted(
            start,testCode,1000,()->true,code->fail("Cancelled code exposed")));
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
