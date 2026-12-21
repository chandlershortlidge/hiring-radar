"""Structural guardrails for the shared product & UI feature map (HIR-1260).

Keeps process/FEATURE_MAP.md anchored to real source files and ensures the
offline runtime UI verification command stays wired in web/package.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURE_MAP = ROOT / "process" / "FEATURE_MAP.md"
WEB_PACKAGE_JSON = ROOT / "web" / "package.json"
WEB_SRC_REF = re.compile(r"\bweb/src/[A-Za-z0-9_./-]+\.(?:jsx?|css)\b")


def test_feature_map_exists_and_is_not_empty() -> None:
    assert FEATURE_MAP.is_file(), "process/FEATURE_MAP.md is missing"
    content = FEATURE_MAP.read_text(encoding="utf-8")
    assert content.strip(), "process/FEATURE_MAP.md is empty"


def test_feature_map_web_src_references_exist() -> None:
    content = FEATURE_MAP.read_text(encoding="utf-8")
    refs = sorted(set(WEB_SRC_REF.findall(content)))
    assert refs, "process/FEATURE_MAP.md must reference at least one web/src/ file"
    missing = [ref for ref in refs if not (ROOT / ref).is_file()]
    assert not missing, f"process/FEATURE_MAP.md references missing web/src files: {missing}"


def test_web_package_defines_verify_ui_and_assets_exist() -> None:
    pkg = json.loads(WEB_PACKAGE_JSON.read_text(encoding="utf-8"))
    scripts = pkg.get("scripts", {})
    assert "verify:ui" in scripts, "web/package.json must define a 'verify:ui' script"
    assert "playwright.verify.config.js" in scripts["verify:ui"]
    assert (ROOT / "web" / "playwright.verify.config.js").is_file()
    assert (ROOT / "web" / "e2e" / "verify-ui.spec.js").is_file()
