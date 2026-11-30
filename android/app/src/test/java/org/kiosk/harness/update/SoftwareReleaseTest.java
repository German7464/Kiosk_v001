package org.kiosk.harness.update;

import org.junit.BeforeClass;
import org.junit.Test;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.delivery.DeliveryJson;

import java.nio.charset.StandardCharsets;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertThrows;

public final class SoftwareReleaseTest {
    private static KeyPair key;
    private static byte[] spki;
    private static final String PACKAGE = "org.kiosk.harness.stage7lab";
    private static final String SIGNER = "a".repeat(64);
    private static final String APK_HASH = "b".repeat(64);
    private static final SoftwareRelease.Installed INSTALLED =
            new SoftwareRelease.Installed(PACKAGE, 1, SIGNER, 30, 1, 1);

    @BeforeClass
    public static void developerKey() throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA");
        generator.initialize(3072);
        key = generator.generateKeyPair();
        spki = key.getPublic().getEncoded();
    }

    private static byte[] catalog() {
        return ("""
                {"schema":1,"product":"kiosk","sequence":7,"issued":1000,"expires":2000,
                 "signer":"%s","targets":{"windows-host":{},"windows-client":{},"android":{
                   "version":"3.0.18","from_version":"3.0.17","data_schema":1,"core_api":1,
                   "files":{"kiosk.apk":{"size":13,"sha256":"%s"}},
                   "application_id":"%s","version_code":2,"from_version_code":1,"apk_signer":"%s","min_sdk":30}}}
                """.formatted(LocalView.digest(spki), APK_HASH, PACKAGE, SIGNER))
                .getBytes(StandardCharsets.UTF_8);
    }

    private static byte[] signature(byte[] catalog) throws Exception {
        Signature signature = Signature.getInstance("SHA256withRSA");
        signature.initSign(key.getPrivate());
        signature.update("Kiosk/SoftwareRelease/v1\0".getBytes(StandardCharsets.US_ASCII));
        signature.update(catalog);
        return signature.sign();
    }

    @Test
    public void exactTargetAndId() throws Exception {
        byte[] catalog = catalog();
        SoftwareRelease release = SoftwareRelease.verify(catalog, signature(catalog), spki,
                INSTALLED, 1500, 6, null);
        assertEquals(7, release.sequence);
        assertEquals(2, release.versionCode);
        assertEquals(APK_HASH, release.sha256);
        assertEquals(LocalView.digest(catalog), release.id);
    }

    @Test
    public void expiryRollbackAndChangedBytesRefused() throws Exception {
        byte[] catalog = catalog();
        byte[] signature = signature(catalog);
        assertEquals("release_expired_or_future", assertThrows(DeliveryJson.Refused.class,
                () -> SoftwareRelease.verify(catalog, signature, spki, INSTALLED, 2000, 0, null)).code);
        assertEquals("release_sequence_refused", assertThrows(DeliveryJson.Refused.class,
                () -> SoftwareRelease.verify(catalog, signature, spki, INSTALLED, 1500, 7, "other")).code);
        catalog[catalog.length - 1] = ' ';
        assertEquals("release_signature_refused", assertThrows(DeliveryJson.Refused.class,
                () -> SoftwareRelease.verify(catalog, signature, spki, INSTALLED, 1500, 0, null)).code);
    }

    @Test
    public void wrongPackageAndSignerRefused() throws Exception {
        byte[] data = catalog();
        byte[] signature = signature(data);
        SoftwareRelease.Installed wrongPackage =
                new SoftwareRelease.Installed("org.kiosk.harness.debug", 1, SIGNER, 36, 1, 1);
        SoftwareRelease.Installed wrongSigner =
                new SoftwareRelease.Installed(PACKAGE, 1, "f".repeat(64), 36, 1, 1);
        assertEquals("update_wrong_application", assertThrows(DeliveryJson.Refused.class,
                () -> SoftwareRelease.verify(data, signature, spki, wrongPackage, 1500, 0, null)).code);
        assertEquals("update_wrong_apk_signer", assertThrows(DeliveryJson.Refused.class,
                () -> SoftwareRelease.verify(data, signature, spki, wrongSigner, 1500, 0, null)).code);
    }
}
