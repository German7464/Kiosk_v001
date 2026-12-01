package org.kiosk.harness.delivery;

import java.io.IOException;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import org.bouncycastle.crypto.agreement.jpake.JPAKEParticipant;
import org.bouncycastle.crypto.agreement.jpake.JPAKEPrimeOrderGroups;
import org.bouncycastle.crypto.agreement.jpake.JPAKERound1Payload;
import org.bouncycastle.crypto.agreement.jpake.JPAKERound2Payload;
import org.bouncycastle.crypto.agreement.jpake.JPAKERound3Payload;
import org.bouncycastle.crypto.digests.SHA256Digest;
import org.bouncycastle.crypto.generators.HKDFBytesGenerator;
import org.bouncycastle.crypto.params.HKDFParameters;
import org.bouncycastle.util.BigIntegers;

/** One peer, one fresh J-PAKE exchange and one sealed profile. */
final class JoinPake {
    private static final String INFO = "kiosk-onboarding-v1";
    static final int FRAME_LIMIT = 7_000;
    static final int BUNDLE_LIMIT = 49_152;
    private final String context;
    private final String peer;
    private final JPAKEParticipant participant;
    private BigInteger material;
    private int step;

    record Round23(String round2, String round3) {}

    JoinPake(String role, String otherRole, String context, char[] password) throws IOException {
        require(role.matches("[a-z]{1,16}") && otherRole.matches("[a-z]{1,16}"));
        require(!role.equals(otherRole) && context.matches("[0-9a-f]{64}"));
        boolean legacy = password.length == 8;
        require(legacy || password.length == 4);
        for (char symbol : password) {
            require(legacy ? symbol >= '0' && symbol <= '9' : JoinOnboarding.ALPHABET.indexOf(symbol) >= 0);
        }
        this.context = context;
        this.peer = otherRole + ":" + context;
        this.participant = new JPAKEParticipant(role + ":" + context, password, JPAKEPrimeOrderGroups.NIST_3072);
    }

    String begin() throws IOException {
        require(step == 0);
        step = 1;
        var round = participant.createRound1PayloadToSend();
        BigInteger[] x1 = round.getKnowledgeProofForX1(), x2 = round.getKnowledgeProofForX2();
        return frame(round.getParticipantId(), round.getGx1(), round.getGx2(), x1[0], x1[1], x2[0], x2[1]);
    }

    Round23 exchange(String first, String second) throws Exception {
        require(step == 1);
        // Consume the attempt before parsing or validating a remote frame.
        step = -1;
        String[] r1 = fields(first, 7);
        participant.validateRound1PayloadReceived(new JPAKERound1Payload(peer,
            element(r1[1]), element(r1[2]), proof(r1, 3), proof(r1, 5)));
        var local = participant.createRound2PayloadToSend();
        String[] r2 = fields(second, 4);
        participant.validateRound2PayloadReceived(new JPAKERound2Payload(peer, element(r2[1]), proof(r2, 2)));
        material = participant.calculateKeyingMaterial();
        var confirmation = participant.createRound3PayloadToSend(material);
        BigInteger[] proof = local.getKnowledgeProofForX2s();
        step = 2;
        return new Round23(frame(local.getParticipantId(), local.getA(), proof[0], proof[1]),
            frame(confirmation.getParticipantId(), confirmation.getMacTag()));
    }

    byte[] open(String confirmation, byte[] nonce, byte[] bundle) throws Exception {
        require(step == 2);
        step = -1;
        BigInteger keyingMaterial = material;
        material = null;
        require(nonce.length == 12 && bundle.length >= 16 && bundle.length <= BUNDLE_LIMIT);
        String[] r3 = fields(confirmation, 2);
        BigInteger tag = decimal(r3[1], true, 79);
        require(tag.bitLength() <= 255);
        participant.validateRound3PayloadReceived(new JPAKERound3Payload(peer, tag), keyingMaterial);
        byte[] raw = BigIntegers.asUnsignedByteArray(keyingMaterial);
        byte[] key = new byte[32];
        try {
            var hkdf = new HKDFBytesGenerator(new SHA256Digest());
            byte[] salt = new byte[32];
            for (int i = 0; i < salt.length; i++) salt[i] = (byte) Integer.parseInt(context.substring(i * 2, i * 2 + 2), 16);
            hkdf.init(new HKDFParameters(raw, salt, INFO.getBytes(StandardCharsets.US_ASCII)));
            hkdf.generateBytes(key, 0, key.length);
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce));
            cipher.updateAAD(context.getBytes(StandardCharsets.US_ASCII));
            return cipher.doFinal(bundle);
        } finally {
            Arrays.fill(raw, (byte) 0);
            Arrays.fill(key, (byte) 0);
        }
    }

    private String[] fields(String value, int count) throws IOException {
        require(value != null && value.length() <= FRAME_LIMIT);
        String[] parts = value.split(",", -1);
        require(parts.length == count && peer.equals(parts[0]));
        return parts;
    }

    private static String frame(String id, BigInteger... values) {
        StringBuilder text = new StringBuilder(id);
        for (BigInteger value : values) text.append(',').append(value);
        return text.toString();
    }

    private static BigInteger[] proof(String[] parts, int index) throws IOException {
        return new BigInteger[]{element(parts[index]), decimal(parts[index + 1], false, 79)};
    }

    private static BigInteger element(String text) throws IOException { return decimal(text, false, 925); }

    private static BigInteger decimal(String text, boolean signed, int limit) throws IOException {
        require(!text.isEmpty() && text.length() <= limit);
        require(text.matches(signed ? "0|-?[1-9][0-9]*" : "0|[1-9][0-9]*"));
        return new BigInteger(text);
    }

    private static void require(boolean valid) throws IOException {
        if (!valid) throw new IOException("onboarding_pake_refused");
    }
}
