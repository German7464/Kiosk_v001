package org.screenaxis.client.lab;

import android.content.Context;

import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.math.BigInteger;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.spec.RSAPublicKeySpec;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

final class Pages {
    private static final String BASE = "1.0.0-light.15";
    private static final String STYLE = "static/css/display_controls.css";
    private static final int MIB = 1024 * 1024;
    private static final String RESOURCE = "static/(?:css/[\\w.-]+\\.css|js/[\\w.-]+\\.js|img/(?:fluent/)?[\\w.-]+\\.(?:png|ico|svg))";
    final String version;
    final String integrity;
    final Map<String, byte[]> files;

    private static Map<String, byte[]> unpack(InputStream source, boolean outer) throws Exception {
        Map<String, byte[]> entries = new HashMap<>();
        int left = (outer ? 40 : 32) * MIB;
        try (ZipInputStream zip = new ZipInputStream(source)) {
            for (ZipEntry item; (item = zip.getNextEntry()) != null;) {
                String name = item.getName();
                Data.require(!item.isDirectory() && !entries.containsKey(name) && entries.size() < 512);
                int max = left;
                if (outer) {
                    if (name.equals("manifest.sig")) max = 512;
                    else if (name.equals("manifest.json")) max = 65536;
                    else Data.require(name.equals("parts/pages") && item.getMethod() == ZipEntry.STORED);
                } else if (name.equals("web.json")) {
                    max = 128 * 1024;
                } else {
                    Data.require(name.matches(RESOURCE) || name.matches("(ru|en|de)/(home|feed|tv)\\.html"));
                }
                byte[] data = Data.read(zip, Math.min(max, left));
                left -= data.length;
                entries.put(name, data);
            }
        }
        return entries;
    }

    static void needs(String available, String minimum) {
        String pattern = "[0-9]{1,6}\\.[0-9]{1,6}\\.[0-9]{1,6}-light\\.[0-9]{1,6}";
        Data.require(available.matches(pattern) && minimum.matches(pattern));
        String[] parts = available.replace("-light", "").split("\\.");
        String[] limits = minimum.replace("-light", "").split("\\.");
        for (int i = 0; i < parts.length; i++) {
            int diff = Integer.parseInt(parts[i]) - Integer.parseInt(limits[i]);
            Data.require(diff >= 0);
            if (diff > 0) return;
        }
    }

    private static byte[] check(JSONObject metadata, byte[] data) throws Exception {
        Data.require(data != null && data.length == metadata.getLong("size"));
        byte[] digest = Data.hash(data);
        Data.require(Data.hex(digest).equals(metadata.getString("sha256")));
        return digest;
    }

    static JSONObject verifiedParts(Context context, byte[] raw, byte[] signature) throws Exception {
        Data.require(raw.length <= 65536 && signature.length <= 512);
        JSONObject manifest = Data.json(raw);
        JSONObject key;
        try (InputStream trust = context.getAssets().open("pages.json")) {
            key = Data.json(Data.read(trust, 16384)).getJSONObject(manifest.getString("key"));
        }
        byte[] modulus = Base64.getDecoder().decode(key.getString("modulus"));
        RSAPublicKeySpec spec = new RSAPublicKeySpec(new BigInteger(1, modulus), BigInteger.valueOf(65537));
        Signature verify = Signature.getInstance("SHA256withRSA");
        verify.initVerify(KeyFactory.getInstance("RSA").generatePublic(spec));
        verify.update(raw);
        Data.require(verify.verify(signature));
        Data.require(manifest.length() == 4 && manifest.getInt("format") == 2 && "kiosk-light".equals(manifest.getString("product")));
        return manifest.getJSONObject("parts");
    }

    Pages(Context context, File bundle, String version, String server) throws Exception {
        this.version = version;
        needs(version, BASE);
        Map<String, byte[]> outer = unpack(new FileInputStream(bundle), true);
        Data.require(outer.size() == 3);
        JSONObject parts = verifiedParts(context, outer.get("manifest.json"), outer.get("manifest.sig"));
        JSONObject pages = parts.getJSONObject("pages");
        JSONObject dependencies = pages.getJSONObject("requires");
        Data.require(parts.length() == 1 && pages.length() == 4 && version.equals(pages.getString("version")) && dependencies.length() == 1);
        needs(dependencies.getString("server"), BASE);
        needs(server, dependencies.getString("server"));
        byte[] payload = outer.get("parts/pages");
        check(pages, payload);
        files = unpack(new ByteArrayInputStream(payload), false);
        JSONObject index = Data.json(files.remove("web.json"));
        JSONObject members = index.getJSONObject("files");
        Data.require(index.length() == 2 && index.getString("version").equals(version) && members.length() == files.size());
        for (String lang : new String[]{"ru", "en", "de"}) {
            for (String page : new String[]{"home", "feed", "tv"}) {
                Data.require(files.containsKey(lang + "/" + page + ".html"));
            }
        }
        Data.require(files.containsKey(STYLE) && files.containsKey("static/js/story_player.js"));
        for (Map.Entry<String, byte[]> entry : files.entrySet()) {
            JSONObject item = members.getJSONObject(entry.getKey());
            Data.require(item.length() == 2);
            check(item, entry.getValue());
        }
        integrity = "sha256-" + Base64.getEncoder().encodeToString(Data.hash(files.get(STYLE)));
    }
}
