import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List

from nsdeploy.bundle.network_config_builder import NetworkConfigBuilder
from nsdeploy.dependency_sources.dependency_workspace_factory import DependencyWorkspaceFactory
from nsdeploy.interfaces.dependency_workspace import DependencyWorkspace
from nsdeploy.plan.resolve import _parse_hocon_content


class NestedIncludeTests(unittest.TestCase):
    """pyhocon resolves an include nested inside an included file against that file's
    directory (config/llm_config.hocon -> config/developer_llm_config.hocon), so the
    prefetcher must materialize nested includes there, not at the source root."""

    def setUp(self) -> None:
        tmp: tempfile.TemporaryDirectory[str] = (
            tempfile.TemporaryDirectory())  # pylint: disable=consider-using-with; closed via addCleanup
        self.addCleanup(tmp.cleanup)
        self.root: Path = Path(tmp.name)
        (self.root / "config").mkdir()
        (self.root / "config" / "llm_config.hocon").write_text(
            'include "developer_llm_config.hocon"\n', encoding="utf-8")
        (self.root / "config" / "developer_llm_config.hocon").write_text(
            '{ "llm_config": { "fallbacks": [ { "model_name": "gpt-test" } ] } }\n', encoding="utf-8")
        self.source: DependencyWorkspace = DependencyWorkspaceFactory.local(self.root)

    def test_nested_include_resolves_relative_to_including_file(self) -> None:
        """Check nested include resolves relative to including file."""
        text: str = '{\n  include "config/llm_config.hocon"\n  "tools": []\n}\n'
        config: Dict[str, Any]
        missing: List[str]
        config, missing = _parse_hocon_content(text, self.source)
        self.assertEqual(missing, [])
        self.assertEqual(config["llm_config"]["fallbacks"][0]["model_name"], "gpt-test")

    def test_truly_missing_nested_include_is_reported_once(self) -> None:
        """Check truly missing nested include is reported once."""
        (self.root / "config" / "llm_config.hocon").write_text(
            'include "developer_llm_config.hocon"\ninclude "nowhere.hocon"\n', encoding="utf-8")
        text: str = '{\n  include "config/llm_config.hocon"\n  "tools": []\n}\n'
        config: Dict[str, Any]
        missing: List[str]
        config, missing = _parse_hocon_content(text, self.source)
        self.assertEqual(config["llm_config"]["fallbacks"][0]["model_name"], "gpt-test")
        ours: List[str] = [m for m in missing if m.startswith("Cannot include file nowhere.hocon")]
        self.assertEqual(len(ours), 1, missing)


class SeedDefaultModelTests(unittest.TestCase):
    """Tests for seeding the default model name from LLM fallbacks."""

    def test_seeds_model_name_from_first_fallback_with_a_model(self) -> None:
        """Check seeds model name from first fallback with a model."""
        config: Dict[str, Any] = {"llm_config": {"fallbacks": [{"class": "openai"}, {"model_name": "gpt-a"},
                                                               {"model_name": "gpt-b"}]}}
        NetworkConfigBuilder.seed_default_model(config)
        self.assertEqual(config["llm_config"]["model_name"], "gpt-a")

    def test_keeps_explicit_model_name(self) -> None:
        """Check keeps explicit model name."""
        config: Dict[str, Any] = {"llm_config": {"model_name": "keep-me", "fallbacks": [{"model_name": "gpt-a"}]}}
        NetworkConfigBuilder.seed_default_model(config)
        self.assertEqual(config["llm_config"]["model_name"], "keep-me")

    def test_noop_without_llm_config_or_fallbacks(self) -> None:
        """Check noop without llm config or fallbacks."""
        config: Dict[str, Any]
        for config in ({}, {"llm_config": None}, {"llm_config": {}}, {"llm_config": {"fallbacks": []}}):
            NetworkConfigBuilder.seed_default_model(config)
            self.assertNotIn("model_name", config.get("llm_config") or {})


if __name__ == "__main__":
    unittest.main()
