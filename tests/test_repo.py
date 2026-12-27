"""That the repository is in order."""
import os
import runpy
import unittest

from tests.helpers import TOOL

ROOT = os.path.dirname(TOOL)


class RepoFilesTest(unittest.TestCase):
    def test_the_tool_is_built_from_the_latest_source(self):
        build = runpy.run_path(os.path.join(ROOT, "tools", "build.py"))
        with open(TOOL, encoding="utf-8") as source:
            is_current = source.read() == build["built"]()
        self.assertTrue(is_current, "after changing src/, run: python3 tools/build.py")
