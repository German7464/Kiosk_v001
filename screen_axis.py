import sys
import tkinter as tk
from tkinter import messagebox

from kiosk.config import Config
from kiosk.core.branding import WINDOWS_ICON
from kiosk.launcher.windows import Tray, close_handle, installation_id, lock_instance
from kiosk.windows_client.desktop import installation_folder
from kiosk.windows_client.setup import SetupWindow
from kiosk.windows_client.runtime_launch import TRIAL, TrialWatch
from kiosk.windows_client.supervision import SESSION, ServiceWatch, launch


def main():
    directory = installation_folder()
    if getattr(sys, "frozen", False) and SESSION not in sys.argv[1:]:
        return launch(directory)
    identity = "Display_" + installation_id(directory)
    handle = lock_instance(identity)
    if not handle:
        return
    root = tk.Tk()
    root.withdraw()
    tray = None
    try:
        root.iconbitmap(str(Config.RESOURCE_STATIC_DIR / WINDOWS_ICON))
        app = SetupWindow(root, Config.RESOURCE_DIR / "display-lab", directory / "ScreenAxisData", identity)
        tray = Tray(identity, app.show, app.exit, tooltip="SCREEN AXIS")
        ServiceWatch(app).poll()
        if TRIAL in sys.argv[1:]:
            from kiosk.windows_client.site_trial import ServerTrial

            watch = ServerTrial if app.role in ("server", "combined") else TrialWatch
            watch(app, sys.argv[sys.argv.index(TRIAL) + 1]).poll()
        root.deiconify()
        root.mainloop()
        return app.outcome
    except Exception as error:
        if TRIAL in sys.argv[1:]:
            return 1
        messagebox.showerror("SCREEN AXIS", f"Could not open the display profile. Check the installation. ({type(error).__name__})")
        raise
    finally:
        if tray:
            tray.close()
        close_handle(handle)


if __name__ == "__main__":
    raise SystemExit(main())
