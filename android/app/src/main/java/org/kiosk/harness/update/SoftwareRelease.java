package org.kiosk.harness.update;

import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.delivery.DeliveryJson;

import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.X509EncodedKeySpec;
import java.util.Map;
import java.util.Set;

/** The Android target is admitted only by a locally pinned developer key. */
public final class SoftwareRelease {
    public record Installed(String packageName, long versionCode, String signer,
                            int sdk, int coreApi, int dataSchema) {}

    private static final int MAX_CATALOG = 32 * 1024;
    private static final long MAX_APK = 768L * 1024 * 1024;
    private static final byte[] DOMAIN = "Kiosk/SoftwareRelease/v1\0".getBytes(StandardCharsets.US_ASCII);
    private static final Set<String> REQUIRED_TARGETS = Set.of("windows-host", "windows-client", "android");

    public final String id;
    public final long sequence;
    public final long expires;
    public final String version;
    public final long versionCode;
    public final long fromVersionCode;
    public final String packageName;
    public final String signer;
    public final long size;
    public final String sha256;

    private SoftwareRelease(String id, long sequence, long expires, String version,
                            long versionCode, long fromVersionCode, String packageName, String signer,
                            long size, String sha256) {
        this.id = id;
        this.sequence = sequence;
        this.expires = expires;
        this.version = version;
        this.versionCode = versionCode;
        this.fromVersionCode = fromVersionCode;
        this.packageName = packageName;
        this.signer = signer;
        this.size = size;
        this.sha256 = sha256;
    }

    public static SoftwareRelease verify(byte[] raw, byte[] signature, byte[] spki,
                                         Installed installed, long now,
                                         long sequenceFloor, String retainedId) throws Exception {
        require(raw.length > 0 && raw.length <= MAX_CATALOG && signature.length == 384
                && spki.length <= 4096, "release_metadata_limit");
        RSAPublicKey key = (RSAPublicKey) KeyFactory.getInstance("RSA")
                .generatePublic(new X509EncodedKeySpec(spki));
        require(key.getModulus().bitLength() == 3072, "release_signer_refused");
        Signature verifier = Signature.getInstance("SHA256withRSA");
        verifier.initVerify(key);
        verifier.update(DOMAIN);
        verifier.update(raw);
        require(verifier.verify(signature), "release_signature_refused");

        Map<String, Object> release = DeliveryJson.object(DeliveryJson.parse(raw, MAX_CATALOG));
        DeliveryJson.keys(release, "schema", "product", "sequence", "issued", "expires", "signer", "targets");
        require(number(release, "schema") == 1 && "kiosk".equals(release.get("product")),
                "release_product_refused");
        require(LocalView.digest(spki).equals(release.get("signer")), "release_signer_refused");
        long issued = number(release, "issued");
        long expires = number(release, "expires");
        long sequence = number(release, "sequence");
        String id = LocalView.digest(raw);
        require(issued > 0 && issued <= now && now < expires && expires - issued <= 90L * 86400,
                "release_expired_or_future");
        require(sequence > 0 && sequence <= (1L << 53) - 1
                && (sequence > sequenceFloor || sequence == sequenceFloor && id.equals(retainedId)),
                "release_sequence_refused");

        Map<String, Object> targets = DeliveryJson.object(release.get("targets"));
        Set<String> allowed = Set.of("windows-host", "windows-client", "windows-server", "android");
        require(targets.keySet().containsAll(REQUIRED_TARGETS) && allowed.containsAll(targets.keySet()),
                "release_targets_invalid");
        Map<String, Object> android = DeliveryJson.object(targets.get("android"));
        DeliveryJson.keys(android, "version", "from_version", "data_schema", "core_api", "files",
                "application_id", "version_code", "from_version_code", "apk_signer", "min_sdk");
        String packageName = DeliveryJson.string(android.get("application_id"));
        String signer = DeliveryJson.string(android.get("apk_signer"));
        String version = DeliveryJson.string(android.get("version"));
        long versionCode = number(android, "version_code");
        long base = number(android, "from_version_code");
        long minSdk = number(android, "min_sdk");
        require(installed.packageName().equals(packageName), "update_wrong_application");
        require(signer.matches("[0-9a-f]{64}") && installed.signer().equals(signer), "update_wrong_apk_signer");
        require(base > 0 && base == installed.versionCode() && base < versionCode
                && versionCode <= 2100000000L, "update_version_incompatible");
        require(minSdk > 0 && minSdk <= installed.sdk(), "update_android_sdk_incompatible");
        require(number(android, "data_schema") == installed.dataSchema(), "update_migration_required");
        require(number(android, "core_api") == installed.coreApi(), "update_core_api_incompatible");
        Map<String, Object> files = DeliveryJson.object(android.get("files"));
        DeliveryJson.keys(files, "kiosk.apk");
        Map<String, Object> apk = DeliveryJson.object(files.get("kiosk.apk"));
        DeliveryJson.keys(apk, "size", "sha256");
        String digest = DeliveryJson.string(apk.get("sha256"));
        long size = number(apk, "size");
        require(size > 0 && size <= MAX_APK && digest.matches("[0-9a-f]{64}"), "release_file_metadata_invalid");
        return new SoftwareRelease(id, sequence, expires, version, versionCode, base, packageName, signer, size, digest);
    }

    private static long number(Map<String, Object> record, String key) throws Exception {
        return DeliveryJson.integer(record.get(key));
    }

    private static void require(boolean valid, String reason) throws DeliveryJson.Refused {
        if (!valid) throw new DeliveryJson.Refused(reason);
    }
}
