package org.kiosk.harness;

import android.app.Application;
import android.content.Context;
import java.util.List;
import org.acra.ACRA;
import org.acra.ReportField;
import org.acra.builder.LastActivityManager;
import org.acra.builder.ReportBuilder;
import org.acra.config.CoreConfiguration;
import org.acra.config.CoreConfigurationBuilder;
import org.acra.config.ReportingAdministrator;
import org.acra.plugins.Plugin;
import org.acra.plugins.PluginLoader;
import org.kiosk.harness.delivery.DeliveryDiagnostics;

/** Use ACRA's uncaught exception hook with no crash-data collection or ACRA sender. */
public final class KioskApplication extends Application {
    @Override public void onCreate() {
        super.onCreate();
        DeliveryDiagnostics.initialize(this);
        try {
            ACRA.init(this, new CoreConfigurationBuilder().withAlsoReportToAndroidFramework(true)
                    .withStopServicesOnCrash(false).withReportContent(ReportField.IS_SILENT)
                    .withPluginLoader(new LocalCrashHook()), false);
        } catch (LinkageError unavailable) { /* The platform handler remains available. */ }
    }

    private static final class LocalCrashHook implements PluginLoader, ReportingAdministrator {
        @Override public <T extends Plugin> List<T> load(Class<T> type) {
            return type == ReportingAdministrator.class ? List.of(type.cast(this)) : List.of();
        }

        @Override public <T extends Plugin> List<T> loadEnabled(CoreConfiguration config, Class<T> type) {
            return load(type);
        }

        @Override public boolean shouldStartCollecting(Context context, CoreConfiguration config, ReportBuilder report) {
            try {
                if (report.getUncaughtExceptionThread() != null) DeliveryDiagnostics.recordUncaught(context);
            } catch (LinkageError unavailable) { /* Never block the platform exception handler. */ }
            return false;
        }

        @Override public boolean shouldFinishActivity(Context context, CoreConfiguration config,
                                                      LastActivityManager activity) {
            return false;
        }
    }
}
