package org.kiosk.harness.core;

import android.content.Context;
import android.content.res.Configuration;
import android.os.LocaleList;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Locale;

/** Interface preference only. The main activity writes; isolated WebView processes read. */
public final class MvpLanguage {
    private static final String FILE = "mvp-interface-language";

    private MvpLanguage() {}

    public static boolean enabled(Context context) {
        return context.getPackageName().endsWith(".mvpfeed");
    }

    public static String normalize(String value) {
        return "en".equals(value) ? "en" : "ru";
    }

    public static String read(Context context) {
        if (!enabled(context)) return "en";
        try {
            Path file = context.getFilesDir().toPath().resolve(FILE);
            return Files.size(file) == 2 ? normalize(new String(Files.readAllBytes(file), StandardCharsets.US_ASCII))
                : "ru";
        } catch (IOException unavailable) {
            return "ru";
        }
    }

    public static void save(Context context, String language) throws IOException {
        if (!enabled(context) || !normalize(language).equals(language))
            throw new IllegalArgumentException("unsupported_interface_language");
        Path directory = context.getFilesDir().toPath();
        Path temporary = Files.createTempFile(directory, "mvp-language-", ".tmp");
        try {
            Files.write(temporary, language.getBytes(StandardCharsets.US_ASCII));
            Files.move(temporary, directory.resolve(FILE),
                StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(temporary);
        }
    }

    public static Context localized(Context base) {
        if (!enabled(base)) return base;
        Configuration configuration = new Configuration(base.getResources().getConfiguration());
        configuration.setLocales(new LocaleList(Locale.forLanguageTag(read(base))));
        return base.createConfigurationContext(configuration);
    }
}
