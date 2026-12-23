import ctypes
from ctypes import wintypes as wt
from pathlib import Path

from kiosk.launcher import browser
from kiosk.launcher.windows import api, kernel, start_browser_process
from kiosk.updates.storage import require
from kiosk.windows_client.desktop import installation_folder
from kiosk.windows_client.portable import profile_folder
from screen_axis import main


def managed_chrome(executable, arguments):
    profile, = [Path(item.partition("=")[2]).resolve() for item in arguments if item.startswith("--user-data-dir=")]
    require(profile.parent == profile_folder(installation_folder())
            and profile.name.startswith("playback-") and executable.name.lower() == "chrome.exe", "invalid_lab_profile")
    return start_browser_process(executable, ["--do-not-de-elevate", *arguments])


if __name__ == "__main__":
    in_job = wt.BOOL()
    check = api(kernel, "IsProcessInJob", wt.BOOL, wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.BOOL))
    require(check(-1, None, ctypes.byref(in_job)) and in_job.value, "test_job_required")
    location = installation_folder()
    require(location.name == "pc" and location.parent.name.startswith("runtime-")
            and location.parents[1].name == "browser-checks" and location.parents[2].name == "build",
            "isolated_lab_required")
    browser.start_browser_process = managed_chrome
    raise SystemExit(main())
