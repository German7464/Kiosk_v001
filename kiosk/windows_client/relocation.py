import time
from uuid import uuid4

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.updates.storage import UpdateError, load, require, write

from .desktop_settings import save_settings
from .session import DisplaySession


def registered_display(desktop):
    require(not desktop.site and desktop.options["role"] in ("display", "portable")
            and desktop.display and desktop.client and desktop.client.profile, "display_registration_required")
    require(not desktop.window("editor"), "close_editor")


def available(desktop):
    registered_display(desktop)
    require(not desktop.exit_locked(), "exit_required")


def disconnect_editor(desktop):
    if desktop.management:
        desktop.management.stop()
        desktop.management = None
    desktop.profiles.pop("editor", None)


def save_address(desktop):
    profile = desktop.client.profile
    desktop.options.update(host=profile["host"], port=profile["port"])
    try:
        save_settings(desktop.settings, desktop.options)
    except (OSError, UpdateError):
        return False
    return True


def change_address(desktop, host, port):
    available(desktop)
    require(not desktop.transfer, "switch_in_progress")
    result = desktop.client.relocate(host, port)
    require(result and result["device_id"] == desktop.display.profile["device_id"], "wrong_server")
    disconnect_editor(desktop)
    return save_address(desktop)


class DisplayTransfer:
    def __init__(self, desktop):
        available(desktop)
        require(not desktop.transfer, "switch_in_progress")
        self.desktop = desktop
        self.source = desktop.client
        self.selection = desktop.device_selection()
        self.previous = load(self.selection)
        self.identifier = uuid4().hex
        self.destination = None
        self.ticket = None
        self.switch_id = None
        self.expires_at = None

    def begin(self, host, port):
        require(not self.destination and not self.desktop.transfer, "switch_in_progress")
        self.destination = DeviceClient(self.selection.parent / self.identifier, create=True)
        self.ticket = self.destination.begin(host, port)
        try:
            response = self.source.request_switch(self.ticket)
        except Exception:
            self.cancel()
            raise
        self.switch_id = response["switch_id"]
        self.expires_at = min(self.ticket.expires_at, response["expires_at"])
        self.desktop.transfer = self
        return self

    def cancel(self):
        closed = True
        if self.switch_id:
            try:
                self.source.cancel_switch(self.switch_id)
            except TransportError as error:
                closed = error.code == "switch_closed"
        if self.destination.pending:
            try:
                self.destination.cancel()
            except TransportError:
                closed = False
        elif self.destination.profile:
            closed = False
        self.desktop.transfer = None
        return closed

    def _verify(self):
        available(self.desktop)
        require(self.desktop.transfer is self and self.desktop.client is self.source
                and load(self.selection) == self.previous, "switch_closed")
        require(time.time() < self.expires_at, "switch_closed")
        self.source.confirm_switch(self.switch_id, self.ticket)

    def _prepare(self):
        if self.destination.pending:
            self.destination.confirm(self.ticket.verification)
        profile = self.destination.profile
        require(profile and profile["server_id"] == self.ticket.server_id
                and profile["device_id"] != self.source.profile["device_id"], "wrong_server")
        desktop = self.desktop
        staged = DisplaySession(self.destination, desktop.folder / "screens", desktop.keys)
        try:
            staged.synchronize()
            require(staged.snapshot and staged.player, "display_not_ready")
        finally:
            staged.stop()
        self.destination.mark_retirement(True)

    def commit(self, verification):
        require(verification == self.ticket.verification, "verification_mismatch")
        self._verify()
        self._prepare()
        self._verify()
        desktop = self.desktop
        disconnect_editor(desktop)
        old = desktop.display
        old.stop()
        try:
            available(desktop)
            desktop.close_playback()
            write(self.selection, self.identifier)
        except Exception:
            desktop.resume_display()
            raise
        desktop.client = self.destination
        desktop.transfer = desktop.display = desktop.unlocked = None
        try:
            self.source.retire_switch(self.switch_id)
            old.revoke_cache()
            self.destination.mark_retirement(False)
        except (TransportError, UpdateError, OSError):
            pass
        saved = save_address(desktop)
        desktop.resume_display()
        return saved
