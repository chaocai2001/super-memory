import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from super_memory.distill import DistillError, LLMConfig, distill, load_config, validate_ops
from super_memory.wiki import WikiStore


class ProviderConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        codex = self.home / "custom-codex"
        environment = mock.patch.dict(os.environ, {"HOME": str(self.home), "CODEX_HOME": str(codex)}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        codex.mkdir()
        (codex / "config.toml").write_text(
            'model="alpha-model"\nmodel_provider="alpha"\n[model_providers.alpha]\n'
            'base_url="https://alpha.invalid/v1"\nenv_key="ALPHA_KEY"\n'
        )
        opencode = self.home / ".config" / "opencode"
        opencode.mkdir(parents=True)
        (opencode / "opencode.json").write_text(json.dumps({
            "model": "beta/beta-model", "provider": {"beta": {"options": {
                "baseURL": "https://beta.invalid/v1", "apiKey": "beta-test-key",
            }}},
        }))

    def test_incomplete_provider_falls_back_as_a_unit(self):
        self.assertEqual(load_config(), LLMConfig("https://beta.invalid/v1", "beta-test-key", "beta-model"))
        with mock.patch.dict(os.environ, ALPHA_KEY="alpha-test-key"):
            self.assertEqual(load_config(), LLMConfig("https://alpha.invalid/v1", "alpha-test-key", "alpha-model"))

    def test_stored_key_requires_matching_origin_for_url_override(self):
        with mock.patch.dict(os.environ, SUPER_MEMORY_BASE_URL="https://BETA.invalid:443/proxy/"):
            self.assertEqual(load_config(), LLMConfig("https://BETA.invalid:443/proxy", "beta-test-key", "beta-model"))
        for url in ("https://alpha.invalid", "https://beta.invalid:8443", "http://beta.invalid"):
            with self.subTest(url=url), mock.patch.dict(os.environ, SUPER_MEMORY_BASE_URL=url):
                with self.assertRaises(DistillError):
                    load_config()

    def test_explicit_key_and_model_override_provider_defaults(self):
        with mock.patch.dict(os.environ, SUPER_MEMORY_API_KEY="explicit-key", SUPER_MEMORY_MODEL="explicit-model"):
            self.assertEqual(load_config(), LLMConfig("https://alpha.invalid/v1", "explicit-key", "explicit-model"))


class DistillOutputTests(unittest.TestCase):
    def test_malformed_model_json_raises_distill_error(self):
        for raw in ('{"ops": [}', '```json\n{"ops": [}\n```'):
            with self.subTest(raw=raw), mock.patch("super_memory.distill._chat_completion", return_value=raw):
                with self.assertRaises(DistillError):
                    distill("transcript", "index", "one", "2026-12-16",
                            cfg=LLMConfig("https://example.invalid", "key", "model"))


class WikiOperationsTests(unittest.TestCase):
    def test_invalid_operation_rejects_the_whole_list(self):
        valid = {"action": "append", "page": "test", "content": "fact"}
        invalid = [
            None, {}, dict(valid, action="update"), dict(valid, page=1), dict(valid, content=" "),
            dict(valid, title=False), dict(valid, section=["section"]), dict(valid, summary=None),
            dict(valid, links="link"), dict(valid, links=[1]), dict(valid, action="create"),
        ]
        for op in invalid:
            with self.subTest(op=op), self.assertRaisesRegex(DistillError, r"ops\[1\]"):
                validate_ops({"ops": [valid, op]})
        with self.assertRaises(DistillError):
            validate_ops({"ops": [valid], "log_entry": {}})
        self.assertEqual(validate_ops({"ops": []})["ops"], [])

    def test_repeated_create_appends_in_place_without_replacing_metadata(self):
        for section in ({}, {"section": "Facts"}):
            with self.subTest(section=section), tempfile.TemporaryDirectory() as tmp:
                wiki = WikiStore(Path(tmp))
                op = {"action": "create", "page": "notes", "title": "Title", "summary": "Summary",
                      "content": "old fact", **section}
                wiki.apply_ops([op], "source-a")
                duplicate = dict(op, title="Other", summary="Changed", content="new fact")
                wiki.apply_ops([duplicate], "source-b")
                wiki.apply_ops([duplicate], "source-b")
                page = wiki.load_page("notes")
                self.assertEqual((page.title, page.summary), ("Title", "Summary"))
                self.assertEqual(page.sections, {section.get("section", "Overview"): "old fact\nnew fact"})
                self.assertEqual(page.sources, ["source-a", "source-b"])

    def test_section_spacing_and_duplicate_headings_preserve_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            wiki = WikiStore(Path(tmp))
            op = dict(action="create", page="notes", summary="notes", section="Facts", content="original")
            wiki.apply_ops([op], "a")
            wiki.apply_ops([dict(op, action="append", section=" Facts  ", content="added")], "b")
            self.assertEqual(wiki.load_page("notes").sections, {"Facts": "original\nadded"})
            with (wiki.pages_dir / "notes.md").open("a") as out:
                out.write("\n## Facts \n\nlegacy\n")
            wiki.apply_ops([dict(op, action="append", content="last")], "c")
            self.assertEqual(wiki.load_page("notes").sections["Facts"].splitlines(),
                             ["original", "added", "legacy", "last"])
            wiki.apply_ops([dict(op, action="revise", section=" Facts ", content="updated")], "d")
            self.assertEqual(wiki.load_page("notes").sections, {"Facts": "updated"})

    def test_prompt_and_templates_use_distinct_source_labels(self):
        from super_memory.prompts import build_distill_user_prompt
        for sid, short in (("session_12345678-rest", "12345678"), ("session_87654321", "87654321"),
                           ("ses_abcdef", "ses_abcd"), ("abcdefgh-rest", "abcdefgh")):
            prompt = build_distill_user_prompt("", "", sid, "2026-12-16")
            self.assertIn(f"(session {short}, 2026-12-16)", prompt)
        for harness in ("codex", "kimi", "claude", "opencode"):
            template = (Path(__file__).resolve().parents[1] / harness / "SKILL.md").read_text()
            self.assertIn("session_12345678", template)
            self.assertNotIn("<id前8位>", template)
