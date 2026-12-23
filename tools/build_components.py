import hashlib
import tempfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from android import build as android
from kiosk.display_cache import signed_pages
from kiosk.features.api.pages import BUNDLED_WEB_VERSION, verify_pages
from kiosk.updates.bundle import dependency_order, page_envelope
from kiosk.updates.page_install import checked_controls
from kiosk.updates.storage import canonical, digest, require, write
from kiosk.windows_client.installation import package
from kiosk.windows_client.runtime_package import transfer
from tools import build_bundle, build_display_lab, build_pages
from tools.build_policy import RELEASE_TRUST, ROOT, require_trust
from tools.build_versions import START
from tools.clean_inventory import check_android, check_content, check_runtime


def input_archive(program, hashes, output):
    with ZipFile(output, "x", ZIP_DEFLATED) as archive:
        for relative in sorted(hashes):
            archive.write(program / relative, relative.as_posix())
    with ZipFile(output) as archive:
        require(len(archive.namelist()) == len(hashes), "changed_runtime")
        for relative, expected in hashes.items():
            with archive.open(relative.as_posix()) as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == expected, "changed_runtime")


def sign_lab(spec, issuer, output):
    manifest = build_bundle.prepare(spec, issuer.key)
    signature = issuer.sign(canonical(manifest))
    build_bundle.pack(spec, manifest, signature, issuer.keys, output)
    return manifest


def original_pages(work, report, mode, keys):
    if mode == "lab":
        path = work / "ScreenAxis/_internal/display-lab/baseline.kiosk-update"
        require(path.resolve() == path, "changed_base")
        raw = signed_pages(keys, START)(path.read_bytes(), BUNDLED_WEB_VERSION)
    else:
        raw = (work / "baseline.zip").read_bytes()
        require(hashlib.sha256(raw).hexdigest() == report["artifacts"]["baseline.zip"]["sha256"], "changed_base")
    if "baseline_sha256" in report:
        require(hashlib.sha256(raw).hexdigest() == report["baseline_sha256"], "changed_base")
    verify_pages(BytesIO(raw), BUNDLED_WEB_VERSION)
    return raw


@contextmanager
def original_renderer(internal):
    from kiosk.config import Config

    previous = Config.RESOURCE_DIR, Config.RESOURCE_STATIC_DIR
    try:
        Config.RESOURCE_DIR = internal
        Config.RESOURCE_STATIC_DIR = internal / "kiosk/static"
        yield
    finally:
        Config.RESOURCE_DIR, Config.RESOURCE_STATIC_DIR = previous


def verify_site(base, package, manifest):
    from kiosk.updates.bundle import inspect_update
    from kiosk.windows_client.site import ScreenSite
    from kiosk.windows_client.site_update import inspect_server

    internal = base / "ScreenAxis/_internal"
    with tempfile.TemporaryDirectory(dir=package.parent) as temp, original_renderer(internal):
        site = ScreenSite(Path(temp) / "site", internal / "display-lab")
        try:
            inspection = inspect_update(site.installation, package, site_server=inspect_server)
            require(inspection.manifest == manifest and
                    (len(inspection.order) == 1 or "pages" not in inspection.order or inspection.page_enclosed),
                    "invalid_bundle_parts")
            return list(inspection.order), inspection.required_bytes
        finally:
            site.stop()


def render(directory, name, part, key, *, baseline=None):
    path = directory / (name + ".zip")
    build_pages.render(path, part["version"])
    checked_controls(path, part["version"], baseline=baseline)
    with ZipFile(path) as archive:
        for item in archive.namelist():
            check_content(archive.read(item))
    spec = {"pages": {**part, "path": path}}
    manifest = directory / (name + ".manifest.json")
    manifest.write_bytes(canonical(build_bundle.prepare(spec, key)))
    return spec, manifest


class Components:
    def __init__(self, work, sdk, report, base=None):
        self.work = work
        self.sdk = sdk
        self.report = report
        self.mode = report["mode"]
        self.versions = report["versions"]["components"]
        self.trust = work / "update-trust.json"
        self.artifacts = []
        self.issuer = None
        self.base = base
        if self.mode == "release":
            require(base is None, "wrong_release_trust")
            write(self.trust, require_trust(RELEASE_TRUST, "release"))
        else:
            require(self.mode == "lab", "unknown_build_mode")
            from tools import build_lab_identity

            if base is None:
                self.issuer = build_lab_identity.create(work)
            else:
                self.issuer = build_lab_identity.resume(base)
                write(self.trust, self.issuer.keys)
        self.keys = require_trust(self.trust, self.mode)
        self.key, = self.keys
        report["update_key_id"] = self.key

    def windows(self):
        print("Подготовка встроенных страниц и программы Windows…", flush=True)
        resources = self.work / "resources"
        resources.mkdir()
        release = {"build": self.report["base"], "version": self.versions["server"]}
        if self.versions["windows"] != release["version"]:
            release["windows"] = self.versions["windows"]
        write(resources / "lab.json", release)
        write(resources / "update-trust.json", self.keys)
        pages = {"version": BUNDLED_WEB_VERSION, "requires": {"server": BUNDLED_WEB_VERSION}}
        spec, manifest = render(self.work, "baseline", pages, self.key)
        pending = None
        if self.mode == "lab":
            sign_lab(spec, self.issuer, resources / "baseline.kiosk-update")
        else:
            pending = spec["pages"]["path"]
            self.artifacts.extend([pending, manifest])
            self.report["pending"].append("Sign baseline.manifest.json and verify the embedded Web package before Windows packaging.")
        self.report["baseline_sha256"] = digest(spec["pages"]["path"])
        build_display_lab.build(self.work, resources, "ScreenAxis", ROOT / "screen_axis.py", "--windowed",
                                pending_pages=pending is not None)
        program = self.work / "ScreenAxis"
        if self.mode == "lab" and self.base is None:
            build_display_lab.installer(self.work)
            return
        hashes = check_runtime(program, self.keys, release, pending_pages=pending)
        require(hashes, "missing_runtime")
        self.report["windows_files"] = len(hashes)
        if pending is not None:
            archive = self.work / "windows-inputs.zip"
            input_archive(program, hashes, archive)
            self.artifacts.append(archive)
            self.report["pending"].append("Decide on EXE Authenticode, rebuild Windows archives and verify final hashes.")
            return
        return hashes

    def apk(self):
        print("Сборка Android и проверка идентификатора, версии, подписи и ресурсов…", flush=True)
        code = self.report["versions"]["android_version_code"]
        apk = android.build(self.sdk, self.trust, mode=self.mode, version_code=code, output_dir=self.work)
        info = android.inspect_apk(self.sdk, apk, self.mode, code)
        require(info["version_name"] == self.report["versions"]["android_version_name"], "wrong_apk_version")
        if self.base:
            require(info["certificate_sha256"] == self.report["base_certificate"], "wrong_lab_certificate")
        self.report["apk"] = info
        if self.mode == "release" or self.base:
            self.report["android_files"] = check_android(apk, self.keys, unsigned=self.mode == "release")
        if self.mode == "release":
            self.report["pending"].append("Sign the aligned APK with the approved Android identity and recheck APK and SHA-256.")
        return apk

    def application(self):
        self.windows()
        apk = self.apk()
        if self.mode == "lab":
            from tools.check_clean_lab import check_delivery

            print("Проверка содержимого установщика, чистого запуска, регистрации и перезапуска…", flush=True)
            self.report.update(check_delivery(self.work, apk, self.keys, self.report["base"]))
            self.artifacts.append(self.work / "ScreenAxisSetup.exe")
        else:
            self.report["pending"].append("Build and audit ScreenAxisSetup.exe after the required inner signatures.")
        self.artifacts.append(apk)

    def update(self, plan, *, baseline=None):
        spec = {}
        if "pages" in plan:
            print("Проверка совместимости Web…", flush=True)
            require("server" in plan or baseline is not None, "changed_base")
            pages, manifest = render(self.work, "pages", plan["pages"], self.key, baseline=baseline)
            self.report["web_compatibility"] = "incoming server" if baseline is None else "verified original baseline"
            if self.mode == "release":
                self.artifacts.extend([pages["pages"]["path"], manifest])
                if len(plan) > 1:
                    self.report["pending"].append("Sign and verify pages.manifest.json before embedding the Web envelope.")
            elif len(plan) == 1:
                spec.update(pages)
            else:
                path = self.work / "pages.kiosk-update"
                sign_lab(pages, self.issuer, path)
                spec["pages"] = {**plan["pages"], "path": path}
        if "windows" in plan or "server" in plan:
            hashes = self.windows()
            if self.mode == "lab":
                program = self.work / "ScreenAxis"
                if "server" in plan:
                    server = self.work / "server.zip"
                    build_bundle.pack_site(program, server, [START["server"]], hashes)
                    spec["server"] = {**plan["server"], "path": server}
                if "windows" in plan:
                    assets = self.work / "windows"
                    package(program, assets)
                    spec["windows"] = {**plan["windows"], "path": assets / "runtime.zip"}
        if "android" in plan:
            apk = self.apk()
            if self.mode == "release":
                self.artifacts.append(apk)
            else:
                spec["android"] = {**plan["android"], "path": apk}
        if self.mode == "release":
            self.prepare_update(plan)
        else:
            self.lab_update(spec, plan)

    def prepare_update(self, plan):
        if set(plan) == {"pages"}:
            self.report["pending"].append("Approve and sign pages.manifest.json for the single Web package.")
            self.report["outer_manifest"] = "pages.manifest.json (unsigned)"
            return
        self.report["pending"].append("Verify finalized components, recompute sizes and SHA-256, then generate and sign the outer manifest.")
        self.report["outer_manifest"] = "blocked by inner signatures"
        draft = self.work / "update-plan.UNSIGNED.json"
        write(draft, {"status": "incomplete", "target_format": self.report["versions"]["format"],
                      "targets": plan, "from": START, "pending": self.report["pending"]})
        self.artifacts.append(draft)

    def lab_update(self, spec, plan):
        print("Проверка зависимостей и вложенных файлов. Подпись LAB…", flush=True)
        require({name: {k: item[k] for k in ("version", "requires")} for name, item in spec.items()} == plan,
                "invalid_bundle_parts")
        parts = build_bundle.prepare(spec, self.key)["parts"]
        dependency_order(parts, START)
        if "pages" in parts and len(parts) > 1:
            with spec["pages"]["path"].open("rb") as stream:
                page_envelope(stream, parts["pages"], self.keys)
        if "windows" in parts:
            transfer(spec["windows"]["path"], self.work / "ScreenAxis", parts["windows"], self.keys, verify_only=True)
        output = self.work / "ScreenAxis-LAB.kiosk-update"
        self.report["manifest"] = sign_lab(spec, self.issuer, output)
        self.report["order"], self.report["required_bytes"] = verify_site(self.base, output, self.report["manifest"])
        self.artifacts.append(output)
