package org.kiosk.harness.publishing;

import android.content.res.AssetManager;
import java.io.IOException;
import java.io.InputStream;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.kiosk.harness.core.LocalView;
import static org.kiosk.harness.delivery.DeliveryJson.*;
import static org.kiosk.harness.delivery.DeliveryProtocol.*;

/**
 * Fixed app-owned local review bundle. The canonical manifest names exactly the
 * four runtime files plus the projection schema, and every entry is bound by its
 * exact length and SHA-256. Nothing is fetched from the network or replaced by
 * the Maintenance server at runtime.
 */
public final class ReviewAssets {
    public static final String DIRECTORY = "maintenance-review";
    public static final String MANIFEST = "review-assets.json";
    public static final String SCHEMA = "projection-v1.schema.json";
    public static final List<String> RUNTIME =
            List.of("index.html", "review.css", "review.js", "messages.json");
    private static final int MAX_ASSET = 256 * 1024;

    public record Bundle(Map<String, byte[]> files) {
        public Bundle {
            files = Map.copyOf(files);
        }

        public byte[] require(String name) throws IOException {
            byte[] value = files.get(name);
            if (value == null) refuse("review_asset_missing");
            return value;
        }
    }

    private ReviewAssets() {}

    /** Validate the canonical manifest and every declared file supplied by the caller. */
    public static Bundle parse(byte[] manifestBytes, Map<String, byte[]> files) throws Exception {
        Map<String, Object> manifest = json(manifestBytes, 65536);
        keys(manifest, "version", "origin", "runtime", "schema", "files");
        need(num(manifest, "version") == 1);
        need(ReviewNavigation.ORIGIN.equals(str(manifest, "origin")));
        List<Object> runtime = array(manifest.get("runtime"));
        need(runtime.size() == RUNTIME.size());
        for (int index = 0; index < RUNTIME.size(); index++) {
            need(RUNTIME.get(index).equals(string(runtime.get(index))));
        }
        String schema = str(manifest, "schema");
        need(SCHEMA.equals(schema));
        Map<String, Object> declared = obj(manifest, "files");
        Set<String> expected = new LinkedHashSet<>(RUNTIME);
        expected.add(SCHEMA);
        need(declared.keySet().equals(expected));
        need(files.keySet().equals(expected));
        Map<String, byte[]> verified = new LinkedHashMap<>();
        for (String name : expected) {
            Map<String, Object> entry = object(declared.get(name));
            keys(entry, "size", "sha256");
            long size = num(entry, "size");
            need(size >= 0 && size <= MAX_ASSET);
            String expectedHash = hash(str(entry, "sha256"));
            byte[] value = files.get(name);
            if (value == null || value.length != size) refuse("review_asset_missing");
            need(expectedHash.equals(LocalView.digest(value)));
            verified.put(name, value);
        }
        return new Bundle(verified);
    }

    public static Bundle load(AssetManager assets) throws IOException {
        Map<String, byte[]> files = new LinkedHashMap<>();
        byte[] manifest;
        try {
            manifest = read(assets, DIRECTORY + "/" + MANIFEST);
            for (String name : RUNTIME) files.put(name, read(assets, DIRECTORY + "/" + name));
            files.put(SCHEMA, read(assets, DIRECTORY + "/" + SCHEMA));
        } catch (IOException unavailable) {
            throw new IOException("review_assets_unavailable");
        }
        try {
            return parse(manifest, files);
        } catch (Exception malformed) {
            throw new IOException("review_assets_invalid");
        }
    }

    private static byte[] read(AssetManager assets, String path) throws IOException {
        try (InputStream stream = assets.open(path)) {
            byte[] value = stream.readNBytes(MAX_ASSET + 1);
            if (value.length == 0 || value.length > MAX_ASSET) refuse("review_asset_missing");
            return value;
        }
    }
}
