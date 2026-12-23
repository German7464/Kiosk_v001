package org.screenaxis.client.lab;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;

import org.json.JSONObject;

import java.io.File;
import java.util.Arrays;
import java.util.Base64;

final class AndroidRelease {
    final String id;
    final String version;
    final long build;
    final long size;
    final String digest;
    final File apk;

    static PackageInfo current(Context context) throws Exception {
        return context.getPackageManager().getPackageInfo(context.getPackageName(), PackageManager.GET_SIGNING_CERTIFICATES);
    }

    static String version(Context context) throws Exception {
        return "1.0.0-light." + current(context).getLongVersionCode();
    }

    AndroidRelease(Context context, JSONObject offer, String pages, String server) throws Exception {
        id = offer.getString("id");
        Data.require(offer.length() == 4 && id.matches("[a-f0-9]{32}") && "android".equals(offer.getString("part")));
        JSONObject parts = Pages.verifiedParts(context, Base64.getDecoder().decode(offer.getString("manifest")),
            Base64.getDecoder().decode(offer.getString("signature")));
        JSONObject android = parts.getJSONObject("android");
        JSONObject dependencies = android.getJSONObject("requires");
        Data.require(android.length() == 4 && dependencies.length() == (dependencies.has("pages") ? 2 : 1));
        Pages.needs(dependencies.getString("server"), "1.0.0-light.15");
        Pages.needs(server, dependencies.getString("server"));
        if (dependencies.has("pages")) Pages.needs(pages, dependencies.getString("pages"));
        version = android.getString("version");
        Data.require(version.matches("1\\.0\\.0-light\\.[1-9][0-9]{0,5}"));
        build = Long.parseLong(version.substring(version.lastIndexOf('.') + 1));
        size = android.getLong("size");
        digest = android.getString("sha256");
        Data.require(android.get("size") instanceof Long && size > 0 && size <= 8L * 1024 * 1024 * 1024
            && digest.matches("[a-f0-9]{64}"));
        apk = new File(context.getNoBackupFilesDir(), id + ".apk");
    }

    void verify(Context context) throws Exception {
        Data.require(DisplayStore.verified(apk, size, digest));
        PackageInfo running = current(context);
        PackageInfo update = context.getPackageManager().getPackageArchiveInfo(apk.getAbsolutePath(),
            PackageManager.GET_SIGNING_CERTIFICATES);
        Data.require(update != null && running.packageName.equals(update.packageName)
            && update.getLongVersionCode() == build && build > running.getLongVersionCode()
            && update.applicationInfo != null && update.applicationInfo.minSdkVersion <= Build.VERSION.SDK_INT
            && update.applicationInfo.targetSdkVersion >= running.applicationInfo.targetSdkVersion
            && update.signingInfo != null && running.signingInfo != null
            && update.signingInfo.getApkContentsSigners().length == 1
            && Arrays.equals(update.signingInfo.getApkContentsSigners(), running.signingInfo.getApkContentsSigners()));
    }

    boolean installed(Context context) throws Exception {
        PackageInfo running = current(context);
        return running.getLongVersionCode() == build && DisplayStore.verified(new File(running.applicationInfo.sourceDir), size, digest);
    }
}
