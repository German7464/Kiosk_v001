package org.screenaxis.client.lab;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;

import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;

final class ExitCode {
    private static final int[] DELAYS = {10, 60, 300, 600, 1800, 3600};

    static int delay(int mistakes) {
        return mistakes > 0 && mistakes % 3 == 0 ? DELAYS[Math.min(mistakes / 3 - 1, DELAYS.length - 1)] : 0;
    }

    static boolean valid(char[] value, String id, String verifier) throws Exception {
        if (value.length != 16 || !id.matches("[0-9a-f]{32}") || !verifier.matches("[0-9a-f]{64}")) return false;
        for (char digit : value) {
            if (digit < '0' || digit > '9') return false;
        }
        byte[] expected = new byte[32];
        for (int i = 0; i < 32; i++) expected[i] = (byte)Integer.parseInt(verifier.substring(2 * i, 2 * i + 2), 16);
        PBEKeySpec spec = new PBEKeySpec(value, id.getBytes(StandardCharsets.US_ASCII), 600000, 256);
        try {
            byte[] actual = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
            try {
                return MessageDigest.isEqual(actual, expected);
            } finally {
                Arrays.fill(actual, (byte)0);
            }
        } finally {
            spec.clearPassword();
        }
    }
}
