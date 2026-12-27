import sys

from kiosk.launcher.windows import Tray, close_handle, installation_id, lock_instance
from kiosk.windows_client.desktop import installation_folder
from kiosk.windows_client.supervision import SESSION, launch


def main():
    if sys.argv[1:2] == ["--axis-maintenance"]:
        from kiosk.windows_client.setup_review import review

        return review(sys.argv[2:])
    if sys.argv[1:2] == ["--axis-view"]:
        from kiosk.windows_client.qt_view import run_view

        return run_view()
    if sys.argv[1:2] == ["--axis-recovery"]:
        from kiosk.windows_client.desktop_rescue import recover

        return recover(sys.argv[2:])
    directory = installation_folder()
    from kiosk.windows_client.setup_windows import maintenance_active

    if maintenance_active(directory):
        return 0
    if getattr(sys, "frozen", False) and SESSION not in sys.argv[1:]:
        return launch(directory)
    from kiosk.config import Config
    from kiosk.windows_client.desktop_core import DesktopCore
    from kiosk.windows_client.runtime_launch import TRIAL

    identity = "Display_" + installation_id(directory)
    handle = lock_instance(identity)
    if not handle:
        return 0
    tray = app = None
    try:
        app = DesktopCore(Config.RESOURCE_DIR / "display-lab", directory / "ScreenAxisData", identity)
        tray = Tray(identity, lambda: app.notify("show"), lambda: app.notify("tray_exit"), tooltip="SCREEN AXIS",
                    maintenance=lambda: app.notify("maintenance") if maintenance_active(directory) else None)
        app.start()
        app.root.run()
        return app.outcome
    except Exception as error:
        if TRIAL not in sys.argv:
            from tkinter import messagebox

            messagebox.showerror("SCREEN AXIS", f"Could not open the display profile. Check the installation. ({type(error).__name__})")
        return 1
    finally:
        if tray:
            tray.close()
        if app:
            app.shutdown()
        close_handle(handle)


if __name__ == "__main__":
    raise SystemExit(main())
