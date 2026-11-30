package org.kiosk.harness;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.core.OriginPolicy;
import static org.junit.Assert.*;

public class MvpLocalVideoTest {
    private static final String MOVIE = "static/uploads/mvp/" + "a1".repeat(16) + ".mp4";
    private static final String ID = "18".repeat(32);
    private static final byte[] VIDEO = "verified range fixture bytes".getBytes(StandardCharsets.UTF_8);
    @Rule public final TemporaryFolder temporary = new TemporaryFolder();

    private static final class Source implements LocalView.Source {
        private final Map<String, byte[]> files = new LinkedHashMap<>();
        private final String videoPath;
        private final Path file;

        Source(String videoPath, Path file, boolean feed, long declaredSize) throws Exception {
            this.videoPath = videoPath;
            this.file = file;
            files.put("index.html", "HTML".getBytes(StandardCharsets.UTF_8));
            files.put("bootstrap.js", "bootstrap".getBytes(StandardCharsets.UTF_8));
            files.put("page_display.js", "view".getBytes(StandardCharsets.UTF_8));
            files.put("page_display.css", "style".getBytes(StandardCharsets.UTF_8));
            files.put(videoPath, VIDEO.clone());
            if (file != null) Files.write(file, VIDEO);
            JSONArray inventory = new JSONArray();
            for (var entry : files.entrySet()) {
                boolean video = entry.getKey().equals(videoPath);
                inventory.put(new JSONObject().put("path", entry.getKey())
                    .put("size", video ? declaredSize : entry.getValue().length)
                    .put("sha256", LocalView.digest(entry.getValue())));
            }
            JSONObject view = new JSONObject().put("schema_version", 2).put("kind", "pages")
                .put("renderer", "pages-v1").put("mode", "tv").put("revision", "test")
                .put("package_sha256", ID).put("files", inventory);
            if (feed) view.put("feed_version", 1);
            files.put("view.json", view.toString().getBytes(StandardCharsets.UTF_8));
        }

        @Override public InputStream open(String name) throws IOException {
            if (name.equals(videoPath) && file != null) return new java.io.FileInputStream(file.toFile());
            byte[] data = files.get(name);
            if (data == null) throw new IOException("missing");
            return new ByteArrayInputStream(data);
        }

        @Override public Set<String> files() { return files.keySet(); }

        LocalView verify() throws IOException {
            return LocalView.verifyPage(this, ID, "tv",
                LocalView.digest(files.get("page_display.js")), LocalView.digest(files.get("page_display.css")));
        }
    }

    @Test public void fileBackedFullAndPartialResponsesKeepTheVerifiedBytes() throws Exception {
        Source source = new Source(MOVIE, temporary.newFile("cached.mp4").toPath(), true, VIDEO.length);
        LocalView view = source.verify();
        assertTrue(view.feed);
        assertEquals("tv", view.mode);
        assertEquals("video/mp4", LocalView.mime(MOVIE));
        LocalView.VideoResponse full = view.video(MOVIE, null);
        assertEquals(200, full.status());
        assertEquals(VIDEO.length, full.length());
        assertNull(full.contentRange());
        try (InputStream stream = full.stream()) { assertArrayEquals(VIDEO, stream.readAllBytes()); }
        LocalView.VideoResponse slice = view.video(MOVIE, "bytes=3-9");
        assertEquals(206, slice.status());
        assertEquals(7, slice.length());
        assertEquals("bytes 3-9/" + VIDEO.length, slice.contentRange());
        try (InputStream stream = slice.stream()) {
            byte[] buffer = new byte[32];
            assertEquals(7, stream.read(buffer));
            assertArrayEquals(java.util.Arrays.copyOfRange(VIDEO, 3, 10), java.util.Arrays.copyOf(buffer, 7));
            assertEquals(-1, stream.read());
        }
    }

    @Test public void openAndSuffixRangesRespectTheEndOfFile() throws Exception {
        LocalView view = new Source(MOVIE, null, true, VIDEO.length).verify();
        for (String request : new String[]{"bytes=-4", "bytes=" + (VIDEO.length - 4) + "-", "BYTES=" + (VIDEO.length - 4) + "-999"}) {
            var response = view.video(MOVIE, request);
            assertEquals(206, response.status());
            assertEquals(4, response.length());
            try (InputStream stream = response.stream()) {
                assertEquals("ytes", new String(stream.readAllBytes(), StandardCharsets.UTF_8));
            }
        }
    }

    @Test public void malformedAndUnsatisfiableRangesExhaustNoBytes() throws Exception {
        LocalView view = new Source(MOVIE, null, true, VIDEO.length).verify();
        for (String request : new String[]{"bytes=-", "bytes=-0", "bytes=4-1", "bytes=0-1,4-7", "bytes=40-50", "bytes=99999999999999999999-", "items=0-1"}) {
            var response = view.video(MOVIE, request);
            assertEquals(request, 416, response.status());
            assertEquals("bytes */" + VIDEO.length, response.contentRange());
            try (InputStream stream = response.stream()) { assertEquals(-1, stream.read()); }
        }
    }

    @Test public void videoRequiresFeedInventoryAndVerifiedLocalOrigin() throws Exception {
        assertThrows(IOException.class, () -> new Source(MOVIE, null, false, VIDEO.length).verify());
        assertThrows(IOException.class, () -> new Source(MOVIE, null, true, 25L * 1024 * 1024 + 1).verify());
        assertThrows(IOException.class, () -> new Source("static/uploads/old.mp4", null, true, VIDEO.length).verify());
        LocalView view = new Source(MOVIE, null, true, VIDEO.length).verify();
        OriginPolicy origin = new OriginPolicy(view);
        assertEquals(MOVIE, origin.resource(OriginPolicy.ORIGIN + "/" + MOVIE, "GET"));
        assertNull(origin.resource("https://remote.invalid/" + MOVIE, "GET"));
        assertNull(origin.resource(OriginPolicy.ORIGIN + "/" + MOVIE + "?other=1", "GET"));
        assertFalse(origin.navigate(OriginPolicy.ORIGIN + "/" + MOVIE, "GET", true));
    }

    @Test public void refusesMediaAlteredAfterTheViewWasAdmitted() throws Exception {
        Path movie = temporary.newFile("tamper.mp4").toPath();
        LocalView view = new Source(MOVIE, movie, true, VIDEO.length).verify();
        byte[] changed = VIDEO.clone();
        changed[changed.length - 1] ^= 1;
        Files.write(movie, changed);
        assertThrows(IOException.class, () -> view.video(MOVIE, "bytes=0-3"));
    }
}
