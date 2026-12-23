package org.screenaxis.client.lab;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.util.Base64;

final class DeviceKey {
    private static final String PROVIDER = "AndroidKeyStore";
    private static final String NAME = "screenaxis-device-v1";
    final byte[] publicKey;
    private final PrivateKey privateKey;

    static DeviceKey staged(boolean alternate) throws Exception {
        retire(alternate);
        return new DeviceKey(true, false, alternate);
    }

    private static String alias(boolean management, boolean alternate) {
        return NAME + (alternate ? ".second" : "") + (management ? ".management" : "");
    }

    DeviceKey(boolean create, boolean management, boolean alternate) throws Exception {
        String alias = alias(management, alternate);
        KeyStore store = KeyStore.getInstance(PROVIDER);
        store.load(null);
        if (!store.containsAlias(alias)) {
            if (!create) throw new SecurityException();
            KeyPairGenerator generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, PROVIDER);
            generator.initialize(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256).build());
            generator.generateKeyPair();
        }
        publicKey = store.getCertificate(alias).getPublicKey().getEncoded();
        privateKey = (PrivateKey) store.getKey(alias, null);
        if (privateKey == null) throw new SecurityException();
    }

    static void retireManager(boolean alternate) throws Exception {
        KeyStore store = KeyStore.getInstance(PROVIDER);
        store.load(null);
        store.deleteEntry(alias(true, alternate));
    }

    static void retire(boolean alternate) throws Exception {
        KeyStore store = KeyStore.getInstance(PROVIDER);
        store.load(null);
        store.deleteEntry(alias(false, alternate));
        store.deleteEntry(alias(true, alternate));
    }

    String sign(byte[] header, byte[] body) throws Exception {
        Signature signature = Signature.getInstance("SHA256withECDSA");
        signature.initSign(privateKey);
        signature.update(header);
        signature.update(body);
        return Base64.getEncoder().encodeToString(signature.sign());
    }
}
