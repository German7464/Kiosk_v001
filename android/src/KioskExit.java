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
        store = context.getSharedPreferences("kiosk_exit", Context.MODE_PRIVATE);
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
