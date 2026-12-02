package org.kiosk.harness.delivery;

import java.io.FileOutputStream;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/** An app-private, bounded queue shared by the display and WebView processes. */
final class DiagnosticQueue {
    static final int CAPACITY = 128;
    static final int BATCH_SIZE = 16;
    private static final long RETENTION_SECONDS = 7L * 24 * 60 * 60;
    private static final int MAX_FILE_BYTES = 64 * 1024;
    private final Path directory, data, temporary, lock;

    DiagnosticQueue(Path directory) {
        this.directory = directory;
        data = directory.resolve("events.json");
        temporary = directory.resolve("events.tmp");
        lock = directory.resolve("events.lock");
    }

    void add(String binding, JSONObject event, long historicalExit, long now) throws Exception {
        access(binding, now, queue -> {
            if (historicalExit > 0) {
                if (historicalExit <= queue.optLong("last_exit", 0)) return null;
                queue.put("last_exit", historicalExit);
            }
            var events = queue.getJSONArray("events");
            if (events.length() >= CAPACITY) {
                int disposable = oldestNonError(events);
                if (disposable < 0 && !important(event)) return null;
                events.remove(Math.max(0, disposable));
            }
            events.put(event);
            write(queue);
            return null;
        });
    }

    private static int oldestNonError(JSONArray events) throws Exception {
        for (int i = 0; i < events.length(); i++) if (!important(events.getJSONObject(i))) return i;
        return -1;
    }

    private static boolean important(JSONObject event) {
        return "critical".equals(event.optString("level")) || "error".equals(event.optString("level"));
    }

    JSONArray batch(String binding, long now) throws Exception {
        return access(binding, now, queue -> {
            var events = queue.getJSONArray("events");
            var batch = new JSONArray();
            for (int i = 0; i < Math.min(events.length(), BATCH_SIZE); i++) batch.put(events.getJSONObject(i));
            return batch;
        });
    }

    void acknowledge(String binding, JSONArray batch, JSONObject response, long now) throws Exception {
        if (response.length() != 1 || !response.has("accepted")) return;
        var accepted = response.getJSONArray("accepted");
        if (accepted.length() > batch.length()) return;
        Set<String> sent = new HashSet<>(), confirmed = new HashSet<>();
        for (int i = 0; i < batch.length(); i++) sent.add(batch.getJSONObject(i).getString("id"));
        for (int i = 0; i < accepted.length(); i++) {
            String id = accepted.getString(i);
            if (!sent.contains(id) || !confirmed.add(id)) return;
        }
        if (confirmed.isEmpty()) return;
        access(binding, now, queue -> {
            var events = queue.getJSONArray("events");
            for (int i = events.length() - 1; i >= 0; i--) {
                if (confirmed.contains(events.getJSONObject(i).getString("id"))) events.remove(i);
            }
            write(queue);
            return null;
        });
    }

    private interface Operation<T> { T run(JSONObject content) throws Exception; }

    private <T> T access(String binding, long now, Operation<T> operation) throws Exception {
        Files.createDirectories(directory);
        try (FileChannel channel = FileChannel.open(lock, StandardOpenOption.CREATE, StandardOpenOption.WRITE);
             var held = channel.tryLock()) {
            if (held == null) throw new java.io.IOException("diagnostic_queue_busy");
            JSONObject queue = read(binding);
            var events = queue.getJSONArray("events");
            for (int i = events.length() - 1; i >= 0; i--) {
                var event = events.optJSONObject(i);
                if (event == null || event.optLong("occurred_at", 0) < now - RETENTION_SECONDS
                        || !DeliveryDiagnostics.safeEvent(event)) events.remove(i);
            }
            return operation.run(queue);
        }
    }

    private JSONObject read(String binding) throws Exception {
        if (Files.isRegularFile(data) && Files.size(data) <= MAX_FILE_BYTES) {
            try {
                var stored = new JSONObject(new String(Files.readAllBytes(data), StandardCharsets.UTF_8));
                if (binding.equals(stored.optString("binding")) && stored.optJSONArray("events") != null
                        && stored.getJSONArray("events").length() <= CAPACITY) return stored;
            } catch (org.json.JSONException malformed) { }
        }
        return new JSONObject().put("binding", binding).put("events", new JSONArray());
    }

    private void write(JSONObject queue) throws Exception {
        byte[] bytes = queue.toString().getBytes(StandardCharsets.UTF_8);
        if (bytes.length > MAX_FILE_BYTES) throw new java.io.IOException("diagnostic_queue_full");
        try (var stream = new FileOutputStream(temporary.toFile())) {
            stream.write(bytes);
            stream.getFD().sync();
        }
        Files.move(temporary, data, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }
}
