package org.kiosk.harness.publishing;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.Test;
import org.kiosk.harness.core.LocalView;
import static org.junit.Assert.*;

public class ReviewAssetsTest {
    private static Map<String, byte[]> files() {
        Map<String, byte[]> files = new LinkedHashMap<>();
        files.put("index.html", "<main></main>".getBytes(StandardCharsets.UTF_8));
        files.put("review.css", "main{display:block}".getBytes(StandardCharsets.UTF_8));
        files.put("review.js", "\"use strict\";".getBytes(StandardCharsets.UTF_8));
        files.put("messages.json", "{\"en\":{}}".getBytes(StandardCharsets.UTF_8));
        files.put("projection-v1.schema.json", "{}".getBytes(StandardCharsets.UTF_8));
        return files;
    }

    private static Map<String, Object> entries(Map<String, byte[]> files) {
        Map<String, Object> entries = new LinkedHashMap<>();
        for (Map.Entry<String, byte[]> entry : files.entrySet()) {
            Map<String, Object> value = new LinkedHashMap<>();
            value.put("size", (long) entry.getValue().length);
            value.put("sha256", LocalView.digest(entry.getValue()));
            entries.put(entry.getKey(), value);
        }
        return entries;
    }

    private static byte[] manifest(Map<String, byte[]> files) throws Exception {
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("version", 1L);
        value.put("origin", ReviewNavigation.ORIGIN);
        value.put("runtime", ReviewAssets.RUNTIME);
        value.put("schema", ReviewAssets.SCHEMA);
        value.put("files", entries(files));
        return PublisherAuthority.canonical(value);
    }

    @Test public void acceptsRealCanonicalManifestShape() throws Exception {
        Map<String, byte[]> files = files();
        ReviewAssets.Bundle bundle = ReviewAssets.parse(manifest(files), files);
        assertEquals(files.keySet(), bundle.files().keySet());
        assertArrayEquals(files.get("review.js"), bundle.require("review.js"));
    }

    @Test public void refusesWrongSizeOrHash() throws Exception {
        Map<String, byte[]> files = files();
        byte[] manifest = manifest(files);
        files.put("review.js", "changed".getBytes(StandardCharsets.UTF_8));
        assertThrows(IOException.class, () -> ReviewAssets.parse(manifest, files));
        Map<String, byte[]> sameSize = files();
        byte[] sameSizeManifest = manifest(sameSize);
        byte[] original = sameSize.get("review.css");
        original[0] = (byte) (original[0] ^ 1);
        assertThrows(IOException.class, () -> ReviewAssets.parse(sameSizeManifest, sameSize));
    }

    @Test public void refusesMissingExtraOrNonObjectEntries() throws Exception {
        Map<String, byte[]> files = files();
        byte[] manifest = manifest(files);
        Map<String, byte[]> missing = new LinkedHashMap<>(files);
        missing.remove("messages.json");
        assertThrows(IOException.class, () -> ReviewAssets.parse(manifest, missing));
        Map<String, byte[]> extra = new LinkedHashMap<>(files);
        extra.put("extra.js", "x".getBytes(StandardCharsets.UTF_8));
        assertThrows(IOException.class, () -> ReviewAssets.parse(manifest, extra));
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("version", 1L);
        value.put("origin", ReviewNavigation.ORIGIN);
        value.put("runtime", ReviewAssets.RUNTIME);
        value.put("schema", ReviewAssets.SCHEMA);
        Map<String, Object> bad = new LinkedHashMap<>();
        for (String name : files.keySet()) bad.put(name, LocalView.digest(files.get(name)));
        value.put("files", bad);
        assertThrows(Exception.class,
                () -> ReviewAssets.parse(PublisherAuthority.canonical(value), files));
    }

    @Test public void refusesWrongOriginRuntimeOrSchema() throws Exception {
        Map<String, byte[]> files = files();
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("version", 1L);
        value.put("origin", "https://other.invalid");
        value.put("runtime", ReviewAssets.RUNTIME);
        value.put("schema", ReviewAssets.SCHEMA);
        value.put("files", entries(files));
        assertThrows(IOException.class,
                () -> ReviewAssets.parse(PublisherAuthority.canonical(value), files));
        Map<String, Object> reversed = new LinkedHashMap<>();
        reversed.put("version", 1L);
        reversed.put("origin", ReviewNavigation.ORIGIN);
        reversed.put("runtime", List.of("review.js", "index.html", "review.css", "messages.json"));
        reversed.put("schema", ReviewAssets.SCHEMA);
        reversed.put("files", entries(files));
        assertThrows(IOException.class,
                () -> ReviewAssets.parse(PublisherAuthority.canonical(reversed), files));
    }
}
