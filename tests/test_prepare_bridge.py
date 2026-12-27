import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kiosk.updates.migrations import DEVICE_FORMAT, DEVICE_MARKER
from kiosk.updates.storage import CLI, ENTRY, UpdateError, canonical, digest, files, load
from kiosk.windows_client.bridge import SOURCE
from tools import prepare_bridge as bridge
from tools.build_policy import APPROVED_KEY
from tools.build_versions import ADOPTED, NEXT, START, update_plan


class PrepareBridgeTests(unittest.TestCase):
    def setUp(self):
        area = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "Переход 14"
        self.enterContext(patch.object(bridge, "OUTPUT", area / "prepared"))
        self.enterContext(patch.object(bridge, "HISTORY", area / "history"))
        self.enterContext(patch.object(bridge, "predecessor"))
        self.programs = []
        steps = []
        source = {"version": bridge.START["version"], "schema": 1}
        for folder, version, schema, _ in bridge.STEPS:
            program = bridge.HISTORY / folder / "Kiosk_v001"
            self.programs.append(program)
            internal = program / "_internal"
            internal.mkdir(parents=True)
            (internal / "build-id.txt").write_text(bridge.REVISION, encoding="ascii")
            identity = {"version": version, "schema": schema, "build": bridge.REVISION}
            (internal / "update-release.json").write_bytes(canonical(identity))
            for entry in ENTRY, CLI:
                (program / entry).write_bytes(entry.encode())
            if schema == 2:
                (program / DEVICE_MARKER).write_bytes(DEVICE_FORMAT)
            raw = canonical(bridge.prepare(program, APPROVED_KEY, [source]))
            steps.append((folder, version, schema, hashlib.sha256(raw).hexdigest()))
            source = {"version": version, "schema": schema}
        self.enterContext(patch.object(bridge, "STEPS", steps))

    def test_exact_format_one_candidates_without_signing(self):
        with patch("subprocess.check_output", side_effect=["0" * 40, b""]) as command:
            prepared = bridge.prepare_bridge()
        self.assertEqual([call.args[0][:2] for call in command.call_args_list], [["git", "rev-parse"], ["git", "status"]])
        report = load(prepared / "report.json")
        self.assertFalse(report["distributable"])
        self.assertEqual(report["signing"], "unsigned")
        self.assertFalse(any(path.suffix in (".sig", ".kiosk-update") for path in files(prepared)))
        for item, step in zip(report["candidates"], bridge.STEPS, strict=True):
            manifest = prepared / step[1] / "manifest.json"
            self.assertEqual(digest(manifest), step[3])
            self.assertEqual(item["manifest_sha256"], step[3])
            self.assertEqual(load(manifest)["format"], 1)
            self.assertEqual(load(manifest)["key"], APPROVED_KEY)
        bridge.check_staged(prepared, APPROVED_KEY)
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        with self.assertRaisesRegex(UpdateError, "changed_bridge_manifest"):
            bridge.check_staged(prepared, APPROVED_KEY)

    def test_reject_relabelled_payload_and_extra_data_before_output(self):
        program = self.programs[0]
        extra = program / "profile.sqlite"
        extra.write_bytes(b"foreign")
        with self.assertRaisesRegex(UpdateError, "unexpected_bridge_files"):
            bridge.prepare_bridge()
        extra.unlink()
        (program / ENTRY).write_bytes(b"current build")
        with self.assertRaisesRegex(UpdateError, "changed_historical_runtime"):
            bridge.prepare_bridge()
        self.assertFalse(bridge.OUTPUT.exists())

    def test_no_fixture_schema_or_alternate_trust(self):
        with self.assertRaisesRegex(UpdateError, "changed_historical_runtime"):
            bridge.inspect(bridge.HISTORY, "0" * 64, staged=False)
        (self.programs[1] / DEVICE_MARKER).unlink()
        with self.assertRaisesRegex(UpdateError, "fixture_schema"):
            bridge.prepare_bridge()
        self.assertFalse(bridge.OUTPUT.exists())

    def test_interruption_preserves_old_run_and_retry_creates_a_new_one(self):
        original = bridge.prepare_bridge()
        with patch.object(bridge, "snapshot_program", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                bridge.prepare_bridge()
        self.assertEqual(list(bridge.OUTPUT.glob("*/report.json")), [original / "report.json"])
        self.assertNotEqual(original, bridge.prepare_bridge())
        bridge.check_staged(original, APPROVED_KEY)

    def test_managed_adoption_precedes_format_two_update(self):
        self.assertEqual(bridge.STEPS[-1][1:3], (SOURCE, 2))
        self.assertEqual(ADOPTED["server"], SOURCE)
        previous = {"server": "1.0.0-light.17", "pages": "1.0.0-light.17"}
        versions, parts, order = update_plan(["server", "pages"], previous, source=ADOPTED)
        self.assertEqual(order, ("server", "pages"))
        self.assertEqual(versions["server"], "1.0.0-light.17")
        self.assertEqual(parts["pages"]["requires"], {"server": versions["server"]})
        self.assertEqual(versions["pages"], "1.0.0-light.17")
        with self.assertRaisesRegex(UpdateError, "downgrade_or_same_version"):
            update_plan(["server", "pages"], previous)
        current, parts, order = update_plan(["server", "pages"])
        self.assertEqual(order, ("server", "pages"))
        self.assertEqual(current, {**START, "server": NEXT["server"], "pages": NEXT["pages"]})
        self.assertEqual(parts["pages"]["requires"], {"server": NEXT["server"]})
