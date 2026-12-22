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
        this(create, false);
    }

    DeviceKey(boolean create, boolean management) throws Exception {
        String alias = management ? NAME + ".management" : NAME;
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

    static void retireManager() throws Exception {
        KeyStore store = KeyStore.getInstance(PROVIDER);
        store.load(null);
        store.deleteEntry(NAME + ".management");
    }

    String sign(byte[] header, byte[] body) throws Exception {
        Signature signature = Signature.getInstance("SHA256withECDSA");
        signature.initSign(privateKey);
        signature.update(header);
        signature.update(body);
        return Base64.getEncoder().encodeToString(signature.sign());
    }
}
