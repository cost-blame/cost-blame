"""What the tests share."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "git-cost-blame")


def load_tool():
    loader = importlib.machinery.SourceFileLoader("cost_blame", TOOL)
    burn = importlib.util.module_from_spec(importlib.util.spec_from_loader("cost_blame", loader))
    loader.exec_module(burn)
    return burn


class RepoTest(unittest.TestCase):
    """Gives each test its own empty repo."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        # So that no test reads or changes the settings of whoever runs it.
        settings = tempfile.NamedTemporaryFile(delete=False)
        settings.close()
        self.addCleanup(os.unlink, settings.name)
        own_settings = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": settings.name})
        own_settings.start()
        self.addCleanup(own_settings.stop)
        self.shell("git", "init", "-q")

    def shell(self, *command):
        return subprocess.run(command, cwd=self.folder.name, capture_output=True, text=True)

    def burn(self, *arguments):
        return self.shell(sys.executable, TOOL, *arguments)

    def write(self, name, text, commit=True):
        with open(os.path.join(self.folder.name, name), "w") as output:
            output.write(text)
        if commit:
            self.shell("git", "add", name)
            self.shell("git", "-c", "user.name=Ana", "-c", "user.email=a@example.com",
                       "commit", "-qm", "add")

    def profile(self, kind):
        with open(os.path.join(self.folder.name, ".git", "cost-blame", kind + ".json")) as source:
            return json.load(source)

    def map_data(self, name):
        with open(os.path.join(self.folder.name, name + ".cost.html")) as source:
            page = source.read()
        self.assertEqual(page.count("</script>"), 1)
        return json.loads(page.split("const DATA = ")[1].split(";\nconst RAMP")[0])
