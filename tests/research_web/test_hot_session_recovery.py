"""Hot handoff binds external harness sessions directly without DSH RPCs."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app.research_web.client import ExternalHarnessRuntimeClient
from app.research_web.hot_handoff import prepare_hot_handoff
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError
from tests.research_web.test_hot_snapshot_publication import bundle


class HotSessionRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.keys = {}
        self.patches = [
            patch(
                "keyring.get_password",
                side_effect=lambda service, account: self.keys.get((service, account)),
            ),
            patch(
                "keyring.set_password",
                side_effect=lambda service, account, value: self.keys.__setitem__(
                    (service, account), value
                ),
            ),
            patch(
                "keyring.delete_password",
                side_effect=lambda service, account: self.keys.pop((service, account), None),
            ),
        ]
        for item in self.patches:
            item.start()
        self.service = ResearchService(ExternalHarnessRuntimeClient(), Store(self.root), owned=True)
        self.record = {
            "runId": str(uuid4()),
            "sessionId": str(uuid4()),
            "targetMode": "fingpt",
            "instanceId": str(uuid4()),
            "evidenceManifestHash": "a" * 64,
        }

    async def asyncTearDown(self):
        await self.service.close()
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    async def test_host_restart_preserves_reserved_external_harness_identity(self):
        first = await self.service.ensure_hot_session(self.record)
        self.assertEqual(first["id"], self.record["sessionId"])
        self.assertEqual(first["execution_engine"], "external_harness")
        self.assertEqual(first["session_family"], "external_harness")
        saved = self.service.store.session(self.record["sessionId"])
        self.assertTrue(saved["created"])
        restarted = ResearchService(ExternalHarnessRuntimeClient(), Store(self.root), owned=True)
        try:
            again = await restarted.ensure_hot_session(self.record)
            self.assertEqual(again["id"], self.record["sessionId"])
            self.assertEqual(again["execution_engine"], "external_harness")
        finally:
            await restarted.close()

    async def test_foreign_run_owner_is_rejected(self):
        await self.service.ensure_hot_session(self.record)
        with self.assertRaises(StoreError):
            await self.service.ensure_hot_session({**self.record, "runId": str(uuid4())})

    async def test_handoff_publishes_one_snapshot_without_starting_execution(self):
        evidence = bundle(self.record["instanceId"], str(uuid4()))
        self.record["evidenceManifestHash"] = evidence["manifestHash"]
        self.record.update(
            briefId=evidence["manifest"]["briefId"],
            version=1,
            materialIds=evidence["manifest"]["materialIds"],
            revision=1,
            state="prepared",
            requestId=str(uuid4()),
        )
        record = self.record

        class Hot:
            async def call(self, operation, *args, **kwargs):
                if operation == "prepare_research_run":
                    return dict(record)
                if operation == "research_evidence":
                    return evidence
                if operation == "advance_research_run":
                    params = args[0]
                    self.owner.assertEqual(params["expectedRevision"], record["revision"])
                    record.update(
                        {
                            key: value
                            for key, value in params.items()
                            if key not in {"expectedRevision"}
                        }
                    )
                    record["revision"] += 1
                    return dict(record)
                raise AssertionError(operation)

        hot = Hot()
        hot.owner = self
        ready = await prepare_hot_handoff(self.service, hot, {}, record["requestId"])
        self.assertEqual(ready["state"], "snapshot_ready")
        self.assertFalse(ready["executionStarted"])
        self.assertTrue(
            (
                self.service.store.directory(record["sessionId"]) / "inputs/hot-context.json"
            ).is_file()
        )
        repeated = await prepare_hot_handoff(self.service, hot, {}, record["requestId"])
        self.assertEqual(repeated["datasetId"], ready["datasetId"])
        self.assertEqual(len(self.service.datahub.snapshots.ids(record["sessionId"])), 1)
