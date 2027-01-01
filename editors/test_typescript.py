"""Tests for generate_typescript.py; run: python -m unittest discover -s editors -p 'test_*.py'"""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import generate_typescript as gen


class TypeScriptGrammarTests(unittest.TestCase):
    def setUp(self):
        self.source = gen.SOURCE.read_bytes()
        self.standard = json.loads(self.source)
        self.rendered = gen.render(self.source)
        self.typescript = json.loads(self.rendered)

    def test_checked_in_grammar_is_current(self):
        self.assertTrue(gen.TARGET.is_file(), "run generate_typescript.py --write")
        self.assertEqual(gen.TARGET.read_bytes(), self.rendered)

    def test_selection_does_not_conflict(self):
        self.assertEqual(self.standard["scopeName"], "source.s0ma")
        self.assertEqual(self.standard["fileTypes"], ["s0ma"])
        self.assertEqual(self.typescript["scopeName"], "source.s0ma.typescript")
        self.assertNotEqual(self.typescript["name"], self.standard["name"])
        self.assertNotIn("fileTypes", self.typescript)
        self.assertNotIn("firstLineMatch", self.typescript)

    def test_body_embeds_typescript(self):
        fence = self.typescript["repository"]["body-fence"]
        self.assertEqual(fence["name"], "meta.embedded.block.typescript")
        self.assertEqual(fence["patterns"], [{"include": "source.ts"}])
        self.assertNotIn(b"source.python", self.rendered)
        self.assertNotIn(b"meta.embedded.block.python", self.rendered)

    def test_dsl_rules_are_unchanged(self):
        self.assertEqual(self.typescript["patterns"], self.standard["patterns"])
        standard = self.standard["repository"]
        typescript = self.typescript["repository"]
        for key in ("name", "patterns", "comment"):
            standard["body-fence"].pop(key, None)
            typescript["body-fence"].pop(key, None)
        self.assertEqual(typescript, standard)

    def test_fence_closes_at_next_declaration(self):
        for grammar in (self.standard, self.typescript):
            with self.subTest(scope=grammar["scopeName"]):
                fence = grammar["repository"]["body-fence"]
                self.assertRegex("---", fence["begin"])
                for header in ("cell parse :: DOMAIN", "module core", "axon a -> b"):
                    self.assertIsNotNone(re.search(fence["end"], header))
                for body in ("export const x: number = 1;", "  module core"):
                    self.assertIsNone(re.search(fence["end"], body))

    def test_changed_source_shape_is_rejected(self):
        self.standard["repository"]["body-fence"]["patterns"] = []
        with self.assertRaises(ValueError):
            gen.render(json.dumps(self.standard).encode("utf-8"))

    def test_check_and_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / gen.TARGET.name
            with mock.patch.object(gen, "TARGET", target), contextlib.redirect_stderr(
                io.StringIO()
            ):
                self.assertEqual(gen.main([]), 1)
                self.assertFalse(target.exists())
                self.assertEqual(gen.main(["--write"]), 0)
                self.assertEqual(target.read_bytes(), self.rendered)
                self.assertEqual(gen.main([]), 0)
                stale = self.rendered + b"\n"
                target.write_bytes(stale)
                self.assertEqual(gen.main([]), 1)
                self.assertEqual(target.read_bytes(), stale)


if __name__ == "__main__":
    unittest.main()
