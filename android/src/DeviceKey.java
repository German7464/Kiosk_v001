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

    DeviceKey(boolean create) throws Exception {
        KeyStore store = KeyStore.getInstance(PROVIDER);
        store.load(null);
        if (!store.containsAlias(NAME)) {
            if (!create) throw new SecurityException();
            KeyPairGenerator generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, PROVIDER);
            generator.initialize(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256).build());
            generator.generateKeyPair();
        }
        publicKey = store.getCertificate(NAME).getPublicKey().getEncoded();
        privateKey = (PrivateKey) store.getKey(NAME, null);
        if (privateKey == null) throw new SecurityException();
    }

    String sign(byte[] header, byte[] body) throws Exception {
        Signature signature = Signature.getInstance("SHA256withECDSA");
        signature.initSign(privateKey);
        signature.update(header);
        signature.update(body);
        return Base64.getEncoder().encodeToString(signature.sign());
    }
}
