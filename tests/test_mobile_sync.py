import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cloudmem.cli import setup_local
from cloudmem.files import file_hash
from cloudmem.mobile_auth import mobile_status
from cloudmem.mobile_bundle import export_snapshot, merge_snapshot
from cloudmem.mobile_sync import Mobile


class MobileTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = setup_local(self.root / "writer")
        self.b = setup_local(self.root / "reader")
        self.files = self.root / "snapshots"
        self.doc = self.root / "测试 demo.md"
        self.doc.write_bytes(b"original")
        self.note = dict(topic="Project", title="Release", summary="Friday",
                         files=[str(self.doc)], state="confirmed")
        self.key = self.a.queue(self.note)["id"]
        self.mobile = Mobile(self.root / "component", self.a.home)

    def test_fixed_scope_does_not_change_parent_environment(self):
        folder = self.mobile.root / "scripts"
        folder.mkdir(parents=True)
        (folder / "cm_cloud_auth_api.py").write_text(
            'import json, os\n'
            'print(json.dumps({"status":"SUCCESS","data":{"localCredentials":'
            '{"deviceIdentity":{"agentCode":os.environ["CMCLOUD_AGENT_CODE"]}}}}))',
            encoding="utf8")
        for host in ("codex", "claude_code"):
            with patch.dict(os.environ, {"CMCLOUD_AGENT_CODE": host}):
                self.assertEqual(mobile_status(self.mobile.root)["agent"], "other")
                self.assertEqual(mobile_status(self.mobile.root, host_scope=True)["agent"], host)
                self.assertEqual(os.environ["CMCLOUD_AGENT_CODE"], host)

    def test_snapshot_roundtrip_no_config_or_unrelated_content(self):
        (self.a.home / "credentials").write_bytes(b"unrelated")
        first, counts = export_snapshot(self.a, self.files, "Demo")
        self.assertEqual(counts, {"records": 1, "withdrawals": 0, "blobs": 1})
        self.assertEqual(export_snapshot(self.a, self.files, "Demo")[0], first)
        with ZipFile(first) as z:
            self.assertEqual(set(z.namelist()), {self.key + ".json", file_hash(self.doc) + ".blob"})
        self.assertEqual(merge_snapshot(self.b, first)["pulled"], 1)
        self.assertEqual(merge_snapshot(self.b, first)["pulled"], 0)
        self.b.open(self.key, self.doc.name, self.root / "out")
        self.assertEqual((self.root / "out").read_bytes(), self.doc.read_bytes())
        self.assertEqual(self.b.rows(), self.a.rows())

    def test_withdrawal_blocks_reimport(self):
        first, _ = export_snapshot(self.a, self.files, "Demo")
        merge_snapshot(self.b, first)
        self.a.forget(self.key)
        second, counts = export_snapshot(self.a, self.files, "Demo")
        self.assertEqual(counts["withdrawals"], 1)
        merge_snapshot(self.b, second)
        merge_snapshot(self.b, first)
        self.assertEqual(self.b.rows(), [])

    def test_malformed_snapshot_rejected_before_import(self):
        real, _ = export_snapshot(self.a, self.files, "Demo")
        with ZipFile(real) as z:
            data = z.read(self.key + ".json")
        for entry in ("../outside", self.key + ".json"):
            raw = self.files / "bad.zip"
            with ZipFile(raw, "w") as z:
                z.writestr(entry, data)
            path = raw.rename(self.files / ("CloudMem-Demo-" + file_hash(raw) + ".zip"))
            with self.assertRaises(ValueError):
                merge_snapshot(self.b, path)
        real.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            merge_snapshot(self.b, real)
        self.assertEqual(self.b.rows(), [])
        self.assertFalse((self.root / "outside").exists())

    def test_offline_edits_remain_conflicting(self):
        first, _ = export_snapshot(self.a, self.files, "Demo")
        merge_snapshot(self.b, first)
        for client, day in ((self.a, "Saturday"), (self.b, "Sunday")):
            client.queue({**self.note, "previous": self.key, "summary": day})
        second, counts = export_snapshot(self.a, self.files, "Demo")
        self.assertEqual(counts["blobs"], 1)
        merge_snapshot(self.b, second)
        self.assertEqual(self.b.recall("Project", compact=True)[0]["conflict_count"], 2)

    def test_plan_requires_confirmation_and_checks_frozen_file(self):
        plan = {"data": {"operationRef": "ref", "planHash": "hash"}}
        with patch.object(self.mobile, "locate", return_value=({"namePath": "/test"}, "folder")), \
                patch.object(self.mobile, "directory", return_value=(None, [])), \
                patch.object(self.mobile, "call", return_value=plan) as call:
            result = self.mobile.transfer("push", self.a, "Demo")
            self.assertEqual(call.call_count, 1)
            self.assertNotIn("operationRef", json.dumps(result))
            name = result["destination"].split("/")[-1]
            path = self.mobile.staging / name
            content = path.read_bytes()
            path.write_bytes(b"modified")
            with self.assertRaises(ValueError):
                self.mobile.confirm(result["plan_id"])
            self.assertEqual(call.call_count, 1)
            path.write_bytes(content)
            call.side_effect = [{"data": {"confirmToken": "once"}},
                                {"data": {"name": name, "fileRef": "reply"}}]
            self.assertEqual(self.mobile.confirm(result["plan_id"])["status"], "uploaded")
            self.assertEqual([c.args[1] for c in call.call_args_list], ["upload", "confirm", "execute"])
            self.assertFalse(path.exists())
            with self.assertRaises(FileNotFoundError):
                self.mobile.confirm(result["plan_id"])

    def test_incomplete_directory_listing_fails_closed(self):
        reply = {"data": {"items": [], "dedicatedRoot": {"namePath": "/test", "rootRef": "a"}},
                 "page": {"complete": False, "nextCursor": "loop"}}
        with patch.object(self.mobile, "call", return_value=reply):
            with self.assertRaises(ValueError):
                self.mobile.transfer("init")
