package org.kiosk.harness.core;

import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.Objects;
import java.util.regex.Pattern;

/** Combined Windows LocalView/cache preflight for an immutable, build-delivered source. */
public final class LocalView {
    public interface Source {
        InputStream open(String path) throws IOException;
        Set<String> files() throws IOException;
    }
    public static final int DESCRIPTOR_LIMIT = 2 * 1024 * 1024;
    public static final long FILE_LIMIT = 64L * 1024 * 1024;
    private static final long VIDEO_LIMIT = 25L * 1024 * 1024;
    public static final long TOTAL_LIMIT = 128L * 1024 * 1024;
    private static final long PAGE_TOTAL_LIMIT = 192L * 1024 * 1024 + DESCRIPTOR_LIMIT + 1024 * 1024;
    private static final Pattern MVP_VIDEO = Pattern.compile("static/uploads/mvp/[0-9a-f]{32}\\.mp4");
    private static final Pattern BYTE_RANGE = Pattern.compile("bytes=([0-9]{0,18})-([0-9]{0,18})", Pattern.CASE_INSENSITIVE);
    private final Source source;
    private final Map<String, Entry> inventory;
    public final String mode, packageIdentity;
    public final boolean feed;
    private static final class Entry {
        final long size;
        final String hash;
        Entry(long size, String hash) { this.size = size; this.hash = hash; }
    }
    private LocalView(Source source, Map<String, Entry> entries, String mode, String identity, boolean feed) {
        this.source = source;
        inventory = Collections.unmodifiableMap(entries);
        this.mode = mode;
        packageIdentity = identity;
        this.feed = feed;
    }
    public static LocalView verify(Source source, String expectedIdentity, String expectedMode,
                                   String trustedJs, String trustedCss) throws IOException {
        try {
            byte[] bytes = readBounded(source.open("view.json"), DESCRIPTOR_LIMIT);
            String json = StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString();
            JsonSyntax.validate(json);
            JSONObject descriptor = new JSONObject(json);
            if (!integer(descriptor.get("schema_version")) || descriptor.getLong("schema_version") != 1
                || !"events-v1".equals(descriptor.get("renderer"))
                || !(descriptor.get("revision") instanceof String) || descriptor.getString("revision").isEmpty()
                || !("kiosk".equals(expectedMode) || "tv".equals(expectedMode))
                || !expectedMode.equals(descriptor.get("mode"))
                || !expectedIdentity.matches("[0-9a-f]{64}")
                || !expectedIdentity.equals(descriptor.get("package_sha256"))) throw failure();
            JSONArray files = descriptor.getJSONArray("files");
            if (files.length() < 3 || files.length() > 10000) throw failure();
            Map<String, Entry> entries = new HashMap<>();
            Set<String> portable = new HashSet<>();
            long total = 0;
            for (int i = 0; i < files.length(); i++) {
                JSONObject item = files.getJSONObject(i);
                if (item.length() != 3 || !(item.get("path") instanceof String)
                    || !integer(item.get("size")) || !(item.get("sha256") instanceof String)) throw failure();
                String path = item.getString("path"), hash = item.getString("sha256");
                long size = item.getLong("size");
                if (!safePath(path) || mime(path) == null || isVideo(path) || !portable.add(path.toLowerCase(Locale.ROOT))
                    || size < 0 || size > FILE_LIMIT || total > TOTAL_LIMIT - size
                    || !hash.matches("[0-9a-f]{64}")) throw failure();
                total += size;
                entries.put(path, new Entry(size, hash));
            }
            if (!entries.keySet().containsAll(Set.of("index.html", "events.js", "events.css"))
                || !entries.get("events.js").hash.equals(trustedJs)
                || !entries.get("events.css").hash.equals(trustedCss)) throw failure();
            Set<String> exact = new HashSet<>(entries.keySet());
            exact.add("view.json");
            if (!exact.equals(source.files())) throw failure();
            LocalView view = new LocalView(source, entries, expectedMode, expectedIdentity, false);
            for (String path : entries.keySet()) view.read(path);
            return view;
        } catch (IOException e) { throw failure(); }
        catch (Exception e) { throw failure(); }
    }
    /** Page-release v2 view generated only from shipped renderer assets and data bytes. */
    public static LocalView verifyPage(Source source, String expectedPackageId, String expectedMode,
                                       String trustedJs, String trustedCss) throws IOException {
        try {
            byte[] bytes = readBounded(source.open("view.json"), DESCRIPTOR_LIMIT);
            String json = StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(bytes)).toString();
            JsonSyntax.validate(json);
            JSONObject descriptor = new JSONObject(json);
            if (!integer(descriptor.get("schema_version")) || descriptor.getLong("schema_version") != 2
                || !"pages".equals(descriptor.get("kind"))
                || !"pages-v1".equals(descriptor.get("renderer"))
                || !(descriptor.get("revision") instanceof String) || descriptor.getString("revision").isEmpty()
                || !("kiosk".equals(expectedMode) || "tv".equals(expectedMode))
                || !expectedMode.equals(descriptor.get("mode"))
                || !expectedPackageId.matches("[0-9a-f]{64}")
                || !expectedPackageId.equals(descriptor.get("package_sha256"))) throw failure();
            boolean feed = descriptor.has("feed_version");
            if (feed && (!integer(descriptor.get("feed_version"))
                || descriptor.getLong("feed_version") != 1L)) throw failure();
            JSONArray files = descriptor.getJSONArray("files");
            if (files.length() < 4 || files.length() > 10004) throw failure();
            Map<String, Entry> entries = new HashMap<>();
            Set<String> portable = new HashSet<>();
            long total = 0;
            for (int i = 0; i < files.length(); i++) {
                JSONObject item = files.getJSONObject(i);
                if (item.length() != 3 || !(item.get("path") instanceof String)
                    || !integer(item.get("size")) || !(item.get("sha256") instanceof String)) throw failure();
                String path = item.getString("path"), hash = item.getString("sha256");
                long size = item.getLong("size");
                if (!safePath(path) || mime(path) == null || !portable.add(path.toLowerCase(Locale.ROOT))
                    || size < 0 || size > FILE_LIMIT || total > PAGE_TOTAL_LIMIT - size
                    || !hash.matches("[0-9a-f]{64}")) throw failure();
                if (path.startsWith("static/uploads/")) {
                    if (!pageImage(path) && !(feed && isVideo(path) && size > 0 && size <= VIDEO_LIMIT))
                        throw failure();
                } else if (!Set.of("index.html", "bootstrap.js", "page_display.js", "page_display.css").contains(path)) {
                    throw failure();
                }
                total += size;
                entries.put(path, new Entry(size, hash));
            }
            if (!entries.keySet().containsAll(Set.of("index.html", "bootstrap.js", "page_display.js", "page_display.css"))
                || !entries.get("page_display.js").hash.equals(trustedJs)
                || !entries.get("page_display.css").hash.equals(trustedCss)) throw failure();
            Set<String> exact = new HashSet<>(entries.keySet());
            exact.add("view.json");
            if (!exact.equals(source.files())) throw failure();
            LocalView view = new LocalView(source, entries, expectedMode, expectedPackageId, feed);
            for (String path : entries.keySet()) {
                if (isVideo(path)) {
                    try (InputStream ignored = view.verifiedVideo(path, entries.get(path))) {}
                } else {
                    view.read(path);
                }
            }
            return view;
        } catch (IOException e) { throw failure(); }
        catch (Exception e) { throw failure(); }
    }
    private static boolean integer(Object value) { return value instanceof Integer || value instanceof Long; }
    public boolean contains(String path) { return inventory.containsKey(path); }
    public static boolean isVideo(String path) { return MVP_VIDEO.matcher(path).matches(); }
    public byte[] read(String path) throws IOException {
        Entry entry = inventory.get(path);
        if (entry == null) throw failure();
        byte[] bytes = readBounded(source.open(path), entry.size);
        if (bytes.length != entry.size || !digest(bytes).equals(entry.hash)) throw failure();
        return bytes;
    }

    /** A local response backed by the same validated file descriptor, never by a remote URL. */
    public record VideoResponse(int status, long length, String contentRange, InputStream stream) {}

    public VideoResponse video(String path, String rangeHeader) throws IOException {
        Entry entry = inventory.get(path);
        if (!feed || !isVideo(path) || entry == null) throw failure();
        long start = 0, end = entry.size - 1;
        if (rangeHeader != null) {
            var range = BYTE_RANGE.matcher(rangeHeader.trim());
            if (!range.matches() || (range.group(1).isEmpty() && range.group(2).isEmpty()))
                return unsatisfied(entry.size);
            if (range.group(1).isEmpty()) {
                long suffix = Long.parseLong(range.group(2));
                if (suffix == 0) return unsatisfied(entry.size);
                start = Math.max(0, entry.size - suffix);
            } else {
                start = Long.parseLong(range.group(1));
                if (!range.group(2).isEmpty()) end = Math.min(end, Long.parseLong(range.group(2)));
                if (start > end) return unsatisfied(entry.size);
            }
        }
        InputStream input = verifiedVideo(path, entry);
        try {
            if (input instanceof FileInputStream file) {
                file.getChannel().position(start);
            } else {
                input.reset();
                if (input.skip(start) != start) throw failure();
            }
            long length = end - start + 1;
            String range = rangeHeader == null ? null : "bytes " + start + "-" + end + "/" + entry.size;
            return new VideoResponse(rangeHeader == null ? 200 : 206, length, range,
                new BoundedVideoStream(input, length));
        } catch (IOException | RuntimeException error) {
            input.close();
            throw error;
        }
    }

    private static VideoResponse unsatisfied(long size) {
        return new VideoResponse(416, 0, "bytes */" + size, new java.io.ByteArrayInputStream(new byte[0]));
    }

    private InputStream verifiedVideo(String path, Entry entry) throws IOException {
        InputStream input = source.open(path);
        try {
            if (!(input instanceof FileInputStream)) {
                if (!input.markSupported()) throw failure();
                input.mark((int) entry.size + 1);
            }
            // Rehash the already opened source before returning bytes. Holding the same
            // stream across verification and response prevents a path swap between them.
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            byte[] buffer = new byte[16384];
            long size = 0;
            for (int n; (n = input.read(buffer)) != -1;) {
                size += n;
                if (n == 0 || size > entry.size) throw failure();
                hash.update(buffer, 0, n);
            }
            if (size != entry.size || !hex(hash.digest()).equals(entry.hash)) throw failure();
            return input;
        } catch (IOException | NoSuchAlgorithmException | RuntimeException error) {
            try { input.close(); } catch (IOException closing) { error.addSuppressed(closing); }
            throw failure();
        }
    }

    private static final class BoundedVideoStream extends FilterInputStream {
        private long remaining;
        BoundedVideoStream(InputStream input, long remaining) {
            super(input);
            this.remaining = remaining;
        }
        @Override public int read() throws IOException {
            if (remaining == 0) return -1;
            int value = in.read();
            if (value == -1) throw failure();
            remaining--;
            return value;
        }
        @Override public int read(byte[] buffer, int offset, int length) throws IOException {
            Objects.checkFromIndexSize(offset, length, buffer.length);
            if (length == 0) return 0;
            if (remaining == 0) return -1;
            int count = in.read(buffer, offset, (int) Math.min(length, remaining));
            if (count < 1) throw failure();
            remaining -= count;
            return count;
        }
        @Override public int read(byte[] buffer) throws IOException {
            return read(buffer, 0, buffer.length);
        }
        @Override public long skip(long count) throws IOException {
            long skipped = in.skip(Math.max(0, Math.min(count, remaining)));
            remaining -= skipped;
            return skipped;
        }
        @Override public int available() throws IOException {
            return (int) Math.min(remaining, in.available());
        }
        @Override public boolean markSupported() { return false; }
        @Override public void mark(int limit) {}
        @Override public void reset() throws IOException { throw new IOException("video_stream_cannot_reset"); }
    }
    public static byte[] readBounded(InputStream stream, long limit) throws IOException {
        try (InputStream input = stream; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] block = new byte[16384];
            long total = 0;
            int count;
            while ((count = input.read(block)) != -1) {
                if (count == 0) throw failure();
                total += count;
                if (total > limit) throw failure();
                out.write(block, 0, count);
            }
            return out.toByteArray();
        }
    }
    public static String digest(byte[] bytes) {
        try {
            return hex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (Exception e) { throw new IllegalStateException(e); }
    }
    private static String hex(byte[] bytes) {
        StringBuilder result = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) {
            result.append(Character.forDigit((value & 255) >>> 4, 16));
            result.append(Character.forDigit(value & 15, 16));
        }
        return result.toString();
    }
    public static boolean safePath(String value) {
        if (value == null || value.isEmpty() || value.contains("\\") || value.contains(":")) return false;
        for (String part : value.split("/", -1))
            if (part.isEmpty() || part.equals(".") || part.equals("..") || part.endsWith(".") || part.endsWith(" ")) return false;
        return true;
    }
    public static String mime(String path) {
        if (path.equals("index.html")) return "text/html";
        if (path.equals("events.js") || path.equals("page_display.js") || path.equals("bootstrap.js")) return "text/javascript";
        if (path.equals("events.css") || path.equals("page_display.css")) return "text/css";
        if (!path.startsWith("static/uploads/")) return null;
        if (isVideo(path)) return "video/mp4";
        int dot = path.lastIndexOf('.');
        if (dot < 0) return null;
        switch (path.substring(dot).toLowerCase(Locale.ROOT)) {
            case ".jpg": case ".jpeg": return "image/jpeg";
            case ".png": return "image/png";
            case ".webp": return "image/webp";
            case ".gif": return "image/gif";
            case ".bmp": return "image/bmp";
            case ".ico": return "image/x-icon";
            default: return null;
        }
    }
    private static boolean pageImage(String path) {
        if (!path.startsWith("static/uploads/")) return false;
        int dot = path.lastIndexOf('.');
        if (dot < 0) return false;
        return switch (path.substring(dot).toLowerCase(Locale.ROOT)) {
            case ".png", ".jpg", ".jpeg", ".webp", ".gif" -> true;
            default -> false;
        };
    }
    private static IOException failure() { return new IOException("invalid_local_view"); }
}
