"""Run the full suite, the non-browser subset, or the real Chromium checks."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import unittest


class SuiteLoader(unittest.TestLoader):
    def __init__(self, scope: str):
        super().__init__()
        self.scope = scope
        self.omitted = 0

    def getTestCaseNames(self, testCaseClass):
        names = super().getTestCaseNames(testCaseClass)
        if self.scope == "all":
            return names
        selected = [
            name for name in names
            if getattr(getattr(testCaseClass, name), "requires_chromium", False) == (self.scope == "browser")
        ]
        self.omitted += len(names) - len(selected)
        return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", nargs="?", choices=("all", "core", "browser"), default="all")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    loader = SuiteLoader(args.scope)
    suite = loader.discover(str(root / "tests"), top_level_dir=str(root))
    if not suite.countTestCases():
        parser.error("没有发现匹配的测试")
    label = {"all": "完整测试", "core": "普通回归，未验收浏览器", "browser": "真实 Chromium 验收"}[args.scope]
    print(f"{label}　执行 {suite.countTestCases()} 项，范围外 {loader.omitted} 项", file=sys.stderr)
    result = unittest.TextTestRunner(verbosity=2 if args.scope == "browser" else 1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
