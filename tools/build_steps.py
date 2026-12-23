import hashlib
import shutil
from pathlib import Path
from zipfile import ZipFile

from android import build as android
from android import variants
from kiosk.updates.bundle import dependency_order, page_envelope
from kiosk.updates.package import PLATFORM
from kiosk.updates.page_install import checked_controls
from kiosk.updates.storage import SHA, canonical, digest, load, require, valid_id
from kiosk.windows_client.installation import package
from kiosk.windows_client.runtime_package import archive_files, transfer
from kiosk.windows_client.site_update import CONTRACT
from tools import build_bundle, build_display_lab
from tools.build_checkpoint import regular
from tools.build_components import (
    android_variant, baseline_part, check_archive, original_pages, release_info, sign_lab, verify_site,
)
from tools.build_policy import RELEASE_TRUST, require_trust
from tools.build_versions import START, describe, update_plan
from tools.clean_inventory import check_android, check_runtime, check_windows


BASELINE = Path("_internal/display-lab/baseline.kiosk-update")
OUTER = "outer.manifest.json"
BUNDLE = "ScreenAxis-LAB.kiosk-update"


def verify_server(path, program, hashes, version, keys):
    contract = canonical({"schema": 2, "platform": PLATFORM, "sources": [START["server"]]})
    with ZipFile(path) as archive:
        archive_files(archive, program, keys, version, component="server")
        require(archive.read(CONTRACT) == contract, "unsupported_source_release")
    check_archive(path, {**hashes, Path(CONTRACT): hashlib.sha256(contract).hexdigest()})


class Steps:
    def __init__(self, inputs, sdk, report, base=None):
        self.inputs = inputs
        self.sdk = sdk
        self.report = report
        self.base = base
        self.mode = report["mode"]
        self.variant = android_variant(report)
        self.plan = report.get("parts", {})
        self.artifacts = []
        self.keys = require_trust(inputs / "update-trust.json", self.mode)
        self.key, = self.keys
        require(report["update_key_id"] == self.key, "invalid_trust_store")
        if self.mode == "release":
            require(self.keys == require_trust(RELEASE_TRUST, "release"), "wrong_release_trust")
        versions = START
        if report["task"] == "update":
            versions, parts, _ = update_plan(self.plan)
            require(self.plan == parts and report["from"] == START, "invalid_bundle_parts")
        else:
            require(report["task"] == self.mode and not self.plan, "invalid_mode")
        require(report["versions"] == describe(self.variant, versions), "invalid_release_version")
        self.windows = not self.plan or bool({"windows", "server"} & self.plan.keys())
        self.android = not self.plan or "android" in self.plan
        self.code = report["versions"]["android_version_code"]
        self.unsigned = inputs / variants.OUTPUTS["release"]

    def lab(self):
        require(self.mode == "lab" and self.variant in ("lab", "trial"), "production_signing_disabled")

    def issuer(self):
        from tools import build_lab_identity

        self.lab()
        work = self.inputs
        if self.plan:
            work = work.parent / self.report["lab_base"]
            require(work.resolve() == work and work.parent == self.inputs.parent and self.base is not None,
                    "changed_base")
        issuer = build_lab_identity.resume(work)
        require(issuer.keys == self.keys, "wrong_lab_identity")
        return issuer

    def pages(self, name):
        part = baseline_part() if name == "baseline" else self.plan["pages"]
        path = regular(self.inputs / (name + ".zip"))
        spec = {"pages": {**part, "path": path}}
        raw = regular(self.inputs / (name + ".manifest.json")).read_bytes()
        require(canonical(build_bundle.prepare(spec, self.key)) == raw, "changed_manifest")
        return spec, raw

    def verify(self):
        if self.plan and self.base is not None:
            record = load(regular(self.base / "report.json"))
            require(record["versions"] == describe(self.variant, START), "changed_base")
        if "pages" in self.plan:
            spec, _ = self.pages("pages")
            baseline = None
            if "server" not in self.plan:
                require(self.base is not None, "changed_base")
                baseline = original_pages(self.base, record, self.mode, self.keys)
            checked_controls(spec["pages"]["path"], self.plan["pages"]["version"], baseline=baseline)
        if self.plan and set(self.plan) != {"pages"}:
            draft = load(regular(self.inputs / "update-plan.UNSIGNED.json"))
            require(draft == {"status": "incomplete", "target_format": self.report["versions"]["format"],
                              "targets": self.plan, "from": START, "pending": self.report["pending"]}, "changed_manifest")
        if self.android:
            apk = regular(self.unsigned)
            info = android.inspect_apk(self.sdk, apk, self.variant, self.code, unsigned=True)
            require(info == self.report["apk"], "wrong_apk_version")
            require(check_android(apk, self.keys, unsigned=True) == self.report["android_files"], "changed_apk")
            if self.mode == "lab":
                self.fingerprint()
        if self.windows:
            spec, _ = self.pages("baseline")
            baseline = spec["pages"]["path"]
            require(digest(baseline) == self.report["baseline_sha256"], "changed_base")
            hashes = check_runtime(self.inputs / "ScreenAxis", self.keys, release_info(self.report), pending_pages=baseline)
            require(self.report["windows_files"] == len(hashes), "changed_runtime")
            check_archive(regular(self.inputs / "windows-inputs.zip"), hashes)
            return hashes

    def fingerprint(self):
        self.lab()
        expected = self.report["expected_certificate"]
        require(valid_id(expected, SHA) and (not self.plan or expected == self.report["base_certificate"]),
                "wrong_lab_certificate")
        return variants.test_fingerprint(expected)

    def signed_apk(self, stage):
        apk = regular(stage / variants.OUTPUTS[self.variant])
        info = android.inspect_apk(self.sdk, apk, self.variant, self.code, expected_certificate=self.fingerprint())
        count = check_android(apk, self.keys)
        with ZipFile(regular(self.unsigned)) as source, ZipFile(apk) as final:
            for name in source.namelist():
                require(source.read(name) == final.read(name), "changed_apk")
        return info, count

    def embed(self, stage, hashes, issuer):
        program = stage / "ScreenAxis"
        program.mkdir()
        with ZipFile(self.inputs / "windows-inputs.zip") as archive:
            for name, expected in hashes.items():
                target = program / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name.as_posix()) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                require(digest(target) == expected, "changed_runtime")
        spec, raw = self.pages("baseline")
        sign_lab(spec, issuer, program / BASELINE, expected=raw)
        return self.runtime(stage)

    def runtime(self, stage):
        program = stage / "ScreenAxis"
        hashes = check_runtime(program, self.keys, release_info(self.report))
        check_archive(regular(self.inputs / "windows-inputs.zip"), {k: v for k, v in hashes.items() if k != BASELINE})
        self.verify_envelope(program / BASELINE, "baseline")
        return hashes

    def verify_envelope(self, path, name):
        spec, raw = self.pages(name)
        part = {**spec["pages"], "size": regular(path).stat().st_size}
        with path.open("rb") as stream:
            require(canonical(page_envelope(stream, part, self.keys)) == raw, "changed_manifest")

    def inner(self, stage):
        self.lab()
        require(stage.resolve() == stage and not any(stage.iterdir()), "fresh_destination_required")
        hashes = self.verify()
        issuer = self.issuer()
        program = stage / "ScreenAxis"
        if self.windows:
            print("Проверка подписанных страниц и комплекта Windows…", flush=True)
            hashes = self.embed(stage, hashes, issuer)
            self.report["windows_files"] = len(hashes)
            if "server" in self.plan:
                build_bundle.pack_site(program, stage / "server.zip", [START["server"]], hashes)
            if "windows" in self.plan:
                package(program, stage / "windows")
        if self.android:
            print("Проверка тестовой подписи APK, сертификата и ресурсов…", flush=True)
            apk = stage / variants.OUTPUTS[self.variant]
            android.sign(self.sdk / variants.TOOLS, self.unsigned, apk, self.variant,
                         expected_certificate=self.fingerprint())
            self.report["apk"], self.report["android_files"] = self.signed_apk(stage)
        if not self.plan:
            from tools.check_clean_lab import check_delivery

            print("Проверка содержимого установщика, чистого запуска, регистрации и перезапуска…", flush=True)
            build_display_lab.installer(stage)
            self.report.update(check_delivery(stage, apk, self.keys, self.report["base"]))
            self.report["pending"] = []
            self.artifacts = [stage / "ScreenAxisSetup.exe", apk]
            return None
        if "pages" in self.plan and len(self.plan) > 1:
            spec, raw = self.pages("pages")
            sign_lab(spec, issuer, stage / "pages.kiosk-update", expected=raw)
        _, manifest = self.components(stage)
        target = stage / OUTER
        with target.open("xb") as stream:
            stream.write(canonical(manifest))
        self.report.update(outer_manifest=OUTER, manifest=manifest,
                           pending=["Review and sign the outer LAB manifest."])
        return target

    def components(self, stage):
        paths = {
            "server": stage / "server.zip", "windows": stage / "windows/runtime.zip",
            "android": stage / variants.OUTPUTS[self.variant],
            "pages": stage / "pages.kiosk-update" if len(self.plan) > 1 else self.inputs / "pages.zip",
        }
        spec = {name: {**part, "path": regular(paths[name])} for name, part in self.plan.items()}
        if self.android:
            require(self.signed_apk(stage) == (self.report["apk"], self.report["android_files"]), "changed_apk")
        if "pages" in self.plan:
            if len(self.plan) == 1:
                self.pages("pages")
            else:
                self.verify_envelope(paths["pages"], "pages")
        if self.windows:
            program = stage / "ScreenAxis"
            hashes = self.runtime(stage)
            if "server" in self.plan:
                verify_server(paths["server"], program, hashes, self.plan["server"]["version"], self.keys)
            if "windows" in self.plan:
                path = paths["windows"]
                part = {**self.plan["windows"], "size": path.stat().st_size, "sha256": digest(path)}
                require(regular(path.with_suffix(".sha256")).read_text(encoding="ascii") == part["sha256"],
                        "damaged_runtime")
                transfer(path, program, part, self.keys, verify_only=True)
        manifest = build_bundle.prepare(spec, self.key)
        dependency_order(manifest["parts"], START)
        return spec, manifest

    def reviewed(self, stage):
        self.lab()
        require(self.plan and self.base is not None, "changed_base")
        spec, manifest = self.components(stage)
        raw = regular(stage / OUTER).read_bytes()
        require(self.report["manifest"] == manifest and canonical(manifest) == raw, "changed_manifest")
        return spec, raw

    def outer(self, stage):
        spec, raw = self.reviewed(stage)
        output = stage / BUNDLE
        require(output.resolve() == output and not output.exists(), "fresh_destination_required")
        manifest = sign_lab(spec, self.issuer(), output, expected=raw)
        self.report["order"], self.report["required_bytes"] = verify_site(self.base, output, manifest)
        self.report["pending"] = []
        self.artifacts = [output]

    def verify_final(self, stage):
        self.lab()
        if self.plan:
            self.reviewed(stage)
            output = regular(stage / BUNDLE)
            order, size = verify_site(self.base, output, self.report["manifest"])
            require((order, size) == (self.report["order"], self.report["required_bytes"]), "changed_manifest")
            self.artifacts = [output]
        else:
            require(self.signed_apk(stage) == (self.report["apk"], self.report["android_files"]), "changed_apk")
            hashes = check_windows(stage, self.keys, self.report["base"])
            require(hashes[Path("ScreenAxis.exe")] == self.report["application"], "changed_runtime")
            check_archive(regular(self.inputs / "windows-inputs.zip"), {k: v for k, v in hashes.items() if k != BASELINE})
            self.verify_envelope(stage / "ScreenAxis" / BASELINE, "baseline")
            self.artifacts = [regular(stage / "ScreenAxisSetup.exe"), stage / variants.OUTPUTS[self.variant]]
