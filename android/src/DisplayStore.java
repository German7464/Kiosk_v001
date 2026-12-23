package org.screenaxis.client.lab;

import android.content.Context;
import android.util.AtomicFile;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Map;
import java.util.Set;

final class DisplayStore {
    private static final int MIB = 1024 * 1024;
    private static final String MEDIA = "/static/uploads/(?:events/(?:(?:kiosk|tv|thumb)/[a-zA-Z0-9_-]{1,128}\\.jpg|audio/[a-zA-Z0-9_-]{1,128}\\.mp3)|icons/[a-zA-Z0-9_-]{1,128}\\.png)";
    private final Context context;
    private final JSONObject profile;
    private final File root;
    private final AtomicFile selection;

    DisplayStore(Context context, JSONObject profile) throws Exception {
        this.context = context.getApplicationContext();
        this.profile = profile;
        String device = profile.getString("device_id");
        String mode = profile.getString("mode");
        Data.require(device.matches("[0-9a-f]{32}") && mode.matches("tv|kiosk") && profile.getString("language").matches("ru|de|en"));
        byte[] ca = Base64.getDecoder().decode(profile.getString("ca"));
        Data.require(SiteConnection.verification(ca, new DeviceKey(false, false, profile.optBoolean("alternate"))).equals(profile.getString("verification")));
        root = new File(context.getFilesDir(), device + "-" + mode);
        if (!root.isDirectory() && !root.mkdir()) throw new IOException();
        selection = new AtomicFile(new File(root, "selection.json"));
    }

    private void save(JSONObject value) throws Exception {
        FileOutputStream output = selection.startWrite();
        try {
            output.write(value.toString().getBytes(StandardCharsets.UTF_8));
            selection.finishWrite(output);
        } catch (Exception error) {
            selection.failWrite(output);
            throw error;
        }
    }

    private JSONObject read() throws Exception {
        if (!selection.getBaseFile().exists()) return new JSONObject();
        try (FileInputStream input = selection.openRead()) {
            return Data.json(Data.read(input, 20 * MIB));
        }
    }

    void revoke() {
        selection.delete();
    }

    private Set<Long> validate(JSONObject manifest) throws Exception {
        Data.require(profile.getString("device_id").equals(manifest.getString("device_id"))
            && profile.getString("server_id").equals(manifest.getString("server_id"))
            && profile.getString("mode").equals(manifest.getString("screen"))
            && manifest.getLong("generation") > 0 && manifest.getLong("generation") < (1L << 53));
        JSONObject display = manifest.getJSONObject("display");
        Data.require(display.getLong("content_version") > 0 && display.getJSONArray("tags") != null
            && display.getJSONObject("settings").getLong("content_version") == display.getLong("content_version"));
        JSONArray events = display.getJSONArray("events");
        Set<Long> ids = new HashSet<>();
        for (int i = 0; i < events.length(); i++) {
            JSONObject event = events.getJSONObject(i);
            Data.require("active".equals(event.getString("status")) && event.getLong("id") > 0 && ids.add(event.getLong("id")));
        }
        return ids;
    }

    SavedDisplay current() throws Exception {
        JSONObject state = read();
        for (String key : new String[]{"active", "previous"}) {
            JSONObject manifest = state.optJSONObject(key);
            if (manifest == null) continue;
            try {
                return open(manifest, null, validate(manifest), (done, total) -> {});
            } catch (Exception damaged) {
                if (key.equals("previous")) throw damaged;
            }
        }
        return null;
    }

    interface Progress {
        void report(long bytes, long total);
    }

    SavedDisplay update(JSONObject manifest, SiteConnection connection, Runnable withdraw, Progress progress) throws Exception {
        Set<Long> allowed = validate(manifest);
        long number = manifest.getLong("generation");
        JSONObject state = read();
        Data.require(number >= state.optLong("highest"));
        JSONObject next = new JSONObject().put("highest", number);
        boolean removed = false;
        for (String key : new String[]{"active", "previous"}) {
            JSONObject cached = state.optJSONObject(key);
            if (cached == null) continue;
            if (allowed.containsAll(validate(cached))) {
                next.put(key, cached);
            } else {
                removed = true;
            }
        }
        if (removed) withdraw.run();
        try {
            save(next);
        } catch (Exception error) {
            if (removed) revoke();
            throw error;
        }
        byte[] body = manifest.toString().getBytes(StandardCharsets.UTF_8);
        SavedDisplay display = open(manifest, connection, allowed, progress);
        JSONObject active = next.optJSONObject("active");
        if (active != null && active.getLong("generation") < number) next.put("previous", active);
        next.put("active", Data.json(body));
        save(next);
        cleanup(next);
        return display;
    }

    private void cleanup(JSONObject state) throws Exception {
        Set<String> keep = new HashSet<>();
        for (String key : new String[]{"active", "previous"}) {
            JSONObject manifest = state.optJSONObject(key);
            if (manifest == null) continue;
            keep.add(manifest.getJSONObject("pages").getString("sha256"));
            JSONObject media = manifest.getJSONObject("media");
            for (Iterator<String> names = media.keys(); names.hasNext();) {
                keep.add(media.getJSONObject(names.next()).getString("sha256"));
            }
        }
        File[] items = root.listFiles();
        if (items == null) return;
        for (File file : items) {
            String name = file.getName();
            if (name.matches("[0-9a-f]{64}(\\.part)?") && !keep.contains(name)) file.delete();
        }
    }

    private static String descriptor(JSONObject item, int limit, Map<String, Integer> sizes) throws Exception {
        String digest = item.getString("sha256");
        long length = item.getLong("size");
        Data.require(digest.matches("[0-9a-f]{64}") && length > 0 && length <= limit && item.length() == 2);
        Integer previous = sizes.put(digest, (int) length);
        Data.require(previous == null || previous == length);
        return digest;
    }

    private SavedDisplay open(JSONObject manifest, SiteConnection connection, Set<Long> ids, Progress progress) throws Exception {
        Map<String, Integer> sizes = new HashMap<>();
        String packageId = descriptor(manifest.getJSONObject("pages"), 40 * MIB, sizes);
        JSONObject media = manifest.getJSONObject("media");
        Data.require(media.length() <= 8192);
        Map<String, File> paths = new HashMap<>();
        for (Iterator<String> names = media.keys(); names.hasNext();) {
            String url = names.next();
            Data.require(url.matches(MEDIA));
            paths.put(url, new File(root, descriptor(media.getJSONObject(url), 128 * MIB, sizes)));
        }
        long total = 0;
        long remaining = 0;
        Map<String, Integer> missing = new HashMap<>();
        for (Map.Entry<String, Integer> item : sizes.entrySet()) {
            String key = item.getKey();
            int size = item.getValue();
            total += size;
            Data.require(total <= 8192L * MIB);
            if (!verified(new File(root, key), size, key)) {
                if (connection == null) throw new IOException();
                missing.put(key, size);
                File part = new File(root, key + ".part");
                if (part.length() > size) Data.require(part.delete());
                remaining += size - part.length();
            }
        }
        if (remaining > 0 && root.getUsableSpace() < remaining + 64 * MIB) throw new IOException("low_space");
        long done = 0;
        progress.report(done, remaining);
        for (Map.Entry<String, Integer> item : missing.entrySet()) {
            String key = item.getKey();
            int size = item.getValue();
            File part = new File(root, key + ".part");
            try (FileOutputStream stream = new FileOutputStream(part, true)) {
                long offset = part.length();
                while (offset < size) {
                    if (Thread.currentThread().isInterrupted()) throw new InterruptedException();
                    int chunk = (int) Math.min(MIB, size - offset);
                    stream.write(connection.fetch(manifest.getLong("generation"), key, offset, chunk));
                    offset += chunk;
                    done += chunk;
                    progress.report(done, remaining);
                }
                stream.getFD().sync();
            }
            if (!verified(part, size, key)) {
                part.delete();
                throw new SecurityException();
            }
            Files.move(part.toPath(), new File(root, key).toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        }
        Pages pages = new Pages(context, new File(root, packageId), manifest.getString("web_version"), profile.getString("server_version"));
        return new SavedDisplay(profile, manifest, pages, paths, ids);
    }

    private static boolean verified(File file, int size, String expected) throws Exception {
        if (!file.isFile() || file.length() != size) return false;
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        try (FileInputStream input = new FileInputStream(file)) {
            byte[] buffer = new byte[65536];
            for (int n; (n = input.read(buffer)) != -1;) digest.update(buffer, 0, n);
        }
        return Data.hex(digest.digest()).equals(expected);
    }
}
