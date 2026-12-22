package org.screenaxis.client.lab;

import android.util.JsonReader;
import android.util.JsonToken;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashSet;

final class Data {
    static void require(boolean valid) {
        if (!valid) throw new SecurityException();
    }

    static String hex(byte[] value) {
        String digits = "0123456789abcdef";
        StringBuilder text = new StringBuilder();
        for (byte b : value) text.append(digits.charAt((b & 255) >> 4)).append(digits.charAt(b & 15));
        return text.toString();
    }

    static byte[] hash(byte[] value) throws Exception {
        return MessageDigest.getInstance("SHA-256").digest(value);
    }

    static byte[] read(InputStream stream, int limit) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[16384];
        for (int n; (n = stream.read(buffer)) != -1;) {
            if (n > limit - out.size()) throw new IOException();
            out.write(buffer, 0, n);
        }
        return out.toByteArray();
    }

    static JSONObject json(byte[] raw) throws Exception {
        try (JsonReader reader = new JsonReader(new InputStreamReader(
                new ByteArrayInputStream(raw), StandardCharsets.UTF_8.newDecoder()))) {
            JSONObject value = (JSONObject) parse(reader, 0);
            require(reader.peek() == JsonToken.END_DOCUMENT);
            return value;
        }
    }

    private static Object parse(JsonReader reader, int depth) throws Exception {
        require(depth < 32);
        switch (reader.peek()) {
            case BEGIN_OBJECT:
                reader.beginObject();
                JSONObject object = new JSONObject();
                HashSet<String> seen = new HashSet<>();
                while (reader.hasNext()) {
                    String name = reader.nextName();
                    require(seen.add(name));
                    object.put(name, parse(reader, depth + 1));
                }
                reader.endObject();
                return object;
            case BEGIN_ARRAY:
                reader.beginArray();
                JSONArray entries = new JSONArray();
                while (reader.hasNext()) entries.put(parse(reader, depth + 1));
                reader.endArray();
                return entries;
            case NULL:
                reader.nextNull();
                return JSONObject.NULL;
            case NUMBER:
                String number = reader.nextString();
                if (number.matches("-?[0-9]+")) return Long.valueOf(number);
                return Double.valueOf(number);
            case BOOLEAN:
                return reader.nextBoolean();
            case STRING:
                return reader.nextString();
            default:
                throw new SecurityException();
        }
    }
}
