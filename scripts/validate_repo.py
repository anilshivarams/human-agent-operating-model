#!/usr/bin/env python3
"""Repository hygiene checks: relative links resolve, JSON parses, no secrets or PII patterns."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\((?!https?://|#|mailto:)([^)\s]+)\)")
FORBIDDEN = {
    "email address": re.compile(r"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com)[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "AWS access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "phone number": re.compile(r"\+\d{1,3}[\s-]?\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4}"),
}
TEXT_SUFFIXES = {".md", ".py", ".json", ".yml", ".yaml", ".tf", ".txt"}


def main() -> int:
    errors: list[str] = []
    files = [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts and p.suffix in TEXT_SUFFIXES]
    for path in files:
        rel = path.relative_to(ROOT)
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".md":
            for target in LINK.findall(text):
                if not (path.parent / target.split("#")[0]).resolve().exists():
                    errors.append(f"{rel}: broken relative link {target}")
        if path.suffix == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                errors.append(f"{rel}: invalid JSON ({exc})")
        if path.name != "validate_repo.py":
            for label, pattern in FORBIDDEN.items():
                if pattern.search(text):
                    errors.append(f"{rel}: possible {label}")
    for err in errors:
        print(f"FAIL {err}")
    print(f"checked {len(files)} files, {len(errors)} problems")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
