from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineProfileBuilder, QWebEngineSettings,
                                    QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor)
from PySide6.QtWidgets import QFileDialog

from kiosk.core.branding import PRODUCT_NAME


def same_origin(url, origin):
    return (url.isValid() and url.scheme() == "http" and not url.userInfo()
            and url.host() == origin.host() and url.port() == origin.port())


def safe_blob(url, origin):
    return url.scheme() == "blob" and same_origin(QUrl(url.toString()[5:]), origin)


class OriginFence(QWebEngineUrlRequestInterceptor):
    def __init__(self, parent, origin):
        super().__init__(parent)
        self.origin = origin

    def interceptRequest(self, info):
        url = info.requestUrl()
        if same_origin(url, self.origin):
            return
        kind = QWebEngineUrlRequestInfo.ResourceType
        if info.resourceType() not in (kind.ResourceTypeMainFrame, kind.ResourceTypeSubFrame):
            if safe_blob(url, self.origin) or url.scheme() == "data":
                return
        info.block(True)


class Page(QWebEnginePage):
    def __init__(self, host, parent):
        super().__init__(host.profile, parent)
        self.host = host
        self.permissionRequested.connect(lambda request: request.deny())
        self.fileSystemAccessRequested.connect(lambda request: request.reject())
        self.certificateError.connect(lambda error: error.rejectCertificate())

    def acceptNavigationRequest(self, url, kind, is_main):
        return same_origin(url, self.host.origin) or (not is_main and url.toString() in ("about:blank", "about:srcdoc"))

    def chooseFiles(self, mode, old_files, accepted):
        modes = QWebEnginePage.FileSelectionMode
        if (self.host.kind != "editor" or not same_origin(self.url(), self.host.origin)
                or mode not in (modes.FileSelectOpen, modes.FileSelectOpenMultiple)):
            return []
        types = {value.lower() for value in accepted}
        if types and types <= {".mp3", "audio/mpeg", "audio/mp3"}:
            filters = "MP3 (*.mp3)"
        elif types and types <= {"image/jpeg", "image/png", "image/webp", "image/*", ".jpg", ".jpeg", ".png", ".webp"}:
            filters = "JPEG, PNG, WebP (*.jpg *.jpeg *.png *.webp)"
        else:
            return []
        many = mode == modes.FileSelectOpenMultiple
        dialog = QFileDialog.getOpenFileNames if many else QFileDialog.getOpenFileName
        files = self.host.choose(dialog, "", filters)
        return (list(files) if many else [files]) if files else []

    def javaScriptConsoleMessage(self, level, message, line, source):
        pass


def profile_for(owner, directory):
    kind = owner.kind
    if kind == "editor":
        builder = QWebEngineProfileBuilder()
        builder.setPersistentStoragePath(str(directory / "storage"))
        builder.setCachePath(str(directory / "cache"))
        builder.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
        builder.setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
        builder.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        profile = builder.createProfile("management", owner)
    else:
        profile = QWebEngineProfile(owner)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
    profile.setHttpCacheMaximumSize(16 * 1024 * 1024)
    profile.setSpellCheckEnabled(False)
    owner.fence = OriginFence(profile, owner.origin)
    profile.setUrlRequestInterceptor(owner.fence)
    prefs = profile.settings()
    flags = QWebEngineSettings.WebAttribute
    prefs.setUnknownUrlSchemePolicy(QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)
    for flag in (flags.LocalContentCanAccessFileUrls, flags.LocalContentCanAccessRemoteUrls, flags.HyperlinkAuditingEnabled,
                 flags.AllowRunningInsecureContent, flags.AllowWindowActivationFromJavaScript, flags.PluginsEnabled,
                 flags.DnsPrefetchEnabled, flags.JavascriptCanOpenWindows, flags.JavascriptCanAccessClipboard,
                 flags.JavascriptCanPaste, flags.NavigateOnDropEnabled):
        prefs.setAttribute(flag, False)
    prefs.setAttribute(flags.WebRTCPublicInterfacesOnly, True)
    prefs.setAttribute(flags.LocalStorageEnabled, kind != "playback")
    prefs.setAttribute(flags.FullScreenSupportEnabled, kind == "editor")
    prefs.setAttribute(flags.PlaybackRequiresUserGesture, kind != "playback")
    return profile


def save_download(owner, item):
    if (owner.kind != "editor" or item.isSavePageDownload()
            or not (same_origin(item.url(), owner.origin) or safe_blob(item.url(), owner.origin))):
        item.cancel()
        return
    suffix = Path(item.suggestedFileName()).suffix.lower()
    if suffix not in {".json", ".zip", ".jpg", ".jpeg", ".png", ".webp", ".mp3"}:
        item.cancel()
        return
    default = "ScreenAxis" + suffix
    choice = owner.choose(QFileDialog.getSaveFileName, default, f"{PRODUCT_NAME} (*{suffix})")
    path = Path(choice)
    if not choice or path.suffix.lower() != suffix:
        item.cancel()
        return
    item.setDownloadDirectory(str(path.parent))
    item.setDownloadFileName(path.name)
    item.accept()
