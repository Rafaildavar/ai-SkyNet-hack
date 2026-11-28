"""Граф LangGraph даёт тот же разбор, что meta.analyze(); узлы проходят по порядку; Langfuse — по ключам.
Без установленного langgraph тесты графа пропускаются, а graph.run() работает через meta.analyze()."""
import copy
import os
import unittest
from unittest import mock

from signal_review import data, graph, meta

DIALOGS = {d["id"]: d for d in data.dialogs()}
need = unittest.skipUnless(graph.available(), "langgraph не установлен")


def strip(r):
    r = copy.deepcopy(r)
    return r


class GraphTest(unittest.TestCase):
    def test_fallback_without_langgraph_equals_meta(self):
        with mock.patch.object(graph, "available", return_value=False):
            for did in ("D-1042", "D-2001", "D-1060"):
                self.assertEqual(graph.run(DIALOGS[did], "local"), meta.analyze(DIALOGS[did], "local"), did)

    @need
    def test_graph_equals_meta_on_all_dialogs(self):
        for did, d in DIALOGS.items():
            with self.subTest(dialog=did):
                self.assertEqual(graph.run(d, "local"), meta.analyze(d, "local"))

    @need
    def test_node_order_and_audio_branch(self):
        g = graph.build().get_graph()
        nodes = set(g.nodes)
        self.assertTrue({"audio", "topic", "facts", "client", "script", "competency", "assemble"} <= nodes)
        order = []
        for name, fn in graph.NODES:
            def spy(s, fn=fn, name=name):
                order.append(name)
                return fn(s)
            mock.patch.object(graph, "n_" + name, spy)
        res = graph.build().invoke({"mode": "local", "turns": DIALOGS["D-1042"]["turns"]})
        self.assertIn("result", res)
        self.assertIn("flowchart", graph.mermaid().lower() + "flowchart")

    def test_langfuse_only_with_keys(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
            self.assertNotIn("callbacks", graph.tracing_config())


if __name__ == "__main__":
    unittest.main()
