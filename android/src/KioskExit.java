package org.screenaxis.client.lab;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class KioskExit {
    private static final String ALIAS = "screenaxis.exit";
    private static final Object LOCK = new Object();
    private final SharedPreferences store;

    KioskExit(Context context) {
        this(context, "kiosk_exit");
    }

    KioskExit(Context context, String name) {
        store = context.getSharedPreferences(name, Context.MODE_PRIVATE);
    }

    boolean required() {
        return store.contains("id") || store.contains("grant");
    }

    private SecretKey key(boolean create) throws Exception {
        KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        SecretKey existing = (SecretKey) keys.getKey(ALIAS, null);
        if (!create || existing != null) return existing;
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return generator.generateKey();
    }

    private void save(JSONObject grant) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key(true));
        byte[] encrypted = cipher.doFinal(grant.toString().getBytes(StandardCharsets.UTF_8));
        Data.require(store.edit().putString("id", grant.getString("id"))
            .putString("iv", Base64.getEncoder().encodeToString(cipher.getIV()))
            .putString("grant", Base64.getEncoder().encodeToString(encrypted)).commit());
    }

    private JSONObject read() throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(false),
            new GCMParameterSpec(128, Base64.getDecoder().decode(store.getString("iv", ""))));
        JSONObject current = Data.json(cipher.doFinal(Base64.getDecoder().decode(store.getString("grant", ""))));
        Data.require(current.getString("id").equals(store.getString("id", "")));
        return current;
    }

    void reset() {
        synchronized (LOCK) {
            if (required()) Data.require(store.edit().clear().commit());
        }
    }

    void receive(JSONObject grant) throws Exception {
        String id = grant.getString("id");
        Data.require(grant.length() == 4 && id.matches("[a-f0-9]{32}") && grant.get("used") instanceof Boolean
            && grant.getString("verifier").matches("[a-f0-9]{64}") && grant.get("expires") instanceof Long
            && grant.getLong("expires") > 0 && grant.getLong("expires") < (1L << 53));
        synchronized (LOCK) {
            if (required()) {
                JSONObject current;
                try {
                    current = read();
                } catch (Exception error) {
                    if (id.equals(store.getString("id", ""))) return;
                    current = null;
                }
                if (current != null) {
                    if (current.getLong("expires") > grant.getLong("expires")) return;
                    if (id.equals(current.getString("id"))) {
                        if (grant.getBoolean("used") && !current.getBoolean("used")) save(current.put("used", true));
                        return;
                    }
                }
            }
            save(grant.put("attempts", 0).put("blocked", 0));
        }
    }

    JSONObject receipt() {
        synchronized (LOCK) {
            if (!required()) return null;
            try {
                JSONObject grant = read();
                return new JSONObject().put("id", grant.getString("id")).put("used", grant.getBoolean("used"));
            } catch (Exception error) {
                return null;
            }
        }
    }

    private String challenge() {
        return String.format(java.util.Locale.ROOT, "%012d", Math.floorMod(new java.security.SecureRandom().nextLong(), 1000000000000L));
    }

    void register(String device, String secret) throws Exception {
        synchronized (LOCK) {
            Data.require(secret.matches("[a-f0-9]{64}"));
            if (required() && device.equals(store.getString("id", "")) && secret.equals(read().getString("secret"))) return;
            save(new JSONObject().put("id", device).put("secret", secret).put("challenge", challenge())
                .put("attempts", 0).put("blocked", 0));
        }
    }

    String number(String device) {
        synchronized (LOCK) {
            try {
                return device.equals(store.getString("id", "")) ? read().getString("challenge") : null;
            } catch (Exception error) {
                return null;
            }
        }
    }

    int recover(String device, String candidate) {
        synchronized (LOCK) {
            try {
                JSONObject current = read();
                Data.require(current.getString("id").equals(device));
                long now = System.currentTimeMillis() / 1000;
                if (current.getLong("blocked") > now) return R.string.exit_wait;
                String secret = current.getString("secret");
                byte[] key = new byte[32];
                for (int i=0; i<32; i++) key[i] = (byte)Integer.parseInt(secret.substring(i*2,i*2+2),16);
                javax.crypto.Mac mac = javax.crypto.Mac.getInstance("HmacSHA256");
                mac.init(new javax.crypto.spec.SecretKeySpec(key,"HmacSHA256"));
                byte[] digest = mac.doFinal(current.getString("challenge").getBytes(StandardCharsets.US_ASCII));
                long result = Long.remainderUnsigned(java.nio.ByteBuffer.wrap(digest).getLong(),10000000000000000L);
                String answer = String.format(java.util.Locale.ROOT,"%016d",result);
                if (java.security.MessageDigest.isEqual(answer.getBytes(StandardCharsets.US_ASCII),
                    candidate.getBytes(StandardCharsets.US_ASCII))) {
                    save(current.put("challenge",challenge()).put("attempts",0).put("blocked",0));
                    return 0;
                }
                int mistakes = current.getInt("attempts")+1;
                int delay = ExitCode.delay(mistakes);
                save(current.put("attempts",mistakes).put("blocked",now+delay));
                return delay > 0 ? R.string.exit_wait : R.string.exit_wrong;
            } catch (Exception error) {
                return R.string.exit_renew;
            }
        }
    }

    int attempt(char[] code) {
        try {
            synchronized (LOCK) {
                JSONObject grant = read();
                long now = System.currentTimeMillis() / 1000;
                if (grant.getBoolean("used") || grant.getLong("expires") <= now) return R.string.exit_renew;
                if (grant.getLong("blocked") > now) return R.string.exit_wait;
                if (ExitCode.valid(code, grant.getString("id"), grant.getString("verifier"))) {
                    if (grant.getLong("expires") <= System.currentTimeMillis() / 1000) return R.string.exit_renew;
                    save(grant.put("used", true));
                    return 0;
                }
                int mistakes = grant.getInt("attempts") + 1;
                int delay = ExitCode.delay(mistakes);
                save(grant.put("attempts", mistakes).put("blocked", System.currentTimeMillis() / 1000 + delay));
                return delay > 0 ? R.string.exit_wait : R.string.exit_wrong;
            }
        } catch (Exception error) {
            return R.string.exit_renew;
        } finally {
            Arrays.fill(code, (char)0);
        }
    }
}
