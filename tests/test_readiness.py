"""固定只读启动就绪；不把调用移出业务计时后冒称总延迟下降。"""
import unittest
from types import SimpleNamespace

from kce_core.adapters.basic_memory import BasicMemoryMCP
from kce_core.errors import KCEError
from kce_core.harness import HarnessGateway


class ReadinessTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_project_recent_probe_and_structured_refusals(self):
        calls = []
        class Session:
            payload = dict(result=dict(results=[], page=1, page_size=1, has_more=False))
            error = False
            async def call_tool(self, name, arguments):
                calls.append((name, arguments))
                return SimpleNamespace(is_error=self.error, structured_content=self.payload, content=[])
        session = Session()
        backend = BasicMemoryMCP(session, project="main")
        ready = getattr(backend, "ready", None)
        self.assertIsNotNone(ready)
        await ready()
        self.assertEqual(calls, [("bm_project", dict(command="recent", since="1d", items=["note"],
            page=1, page_size=1, project="main", output_format="json"))])
        for payload in (dict(result=dict(results=[], guidance="index required")),
                        dict(result=dict(results=[{}, {}], page=1, page_size=1, has_more=False)),
                        dict(result=dict(results=[], page=True, page_size=1, has_more=False)),
                        dict(result=dict(results=[], page=1, page_size=1, has_more="false")),
                        dict(result=dict(rows=[], page=1, page_size=1, has_more=False))):
            session.payload = payload
            with self.assertRaises(KCEError) as refused:
                await ready()
            self.assertEqual(refused.exception.code, "UNAVAILABLE")
        session.error = True
        with self.assertRaises(KCEError):
            await ready()

    async def test_observatory_preflight_discards_heat_and_keeps_failure_rules(self):
        calls = []
        class Heat:
            failure = None
            def snapshot(self, **options):
                calls.append(options)
                if self.failure:
                    raise KCEError(self.failure, "synthetic")
                return {"must-not-be-cached": object()}
        heat = Heat()
        gateway = HarnessGateway.__new__(HarnessGateway)
        gateway.router = SimpleNamespace(heat=heat, clock=lambda: "synthetic-clock")
        self.assertIsNone(gateway.prepare_observatory())
        self.assertEqual(calls, [dict(as_of="synthetic-clock")])
        self.assertEqual(set(gateway.__dict__), {"router"})
        heat.failure = "UNAVAILABLE"
        self.assertIsNone(gateway.prepare_observatory())
        heat.failure = "FORBIDDEN"
        with self.assertRaises(KCEError):
            gateway.prepare_observatory()
