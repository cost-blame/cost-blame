"""Dollars and the choice of machine."""
import json
import os
import subprocess
import sys

from tests.helpers import TOOL, RepoTest, load_tool
from tests.test_commits import SLOW_SHOP, FAST_SHOP


class MachineChoiceTest(RepoTest):
    """The machine is asked for once, and then used for every dollar figure."""

    def chosen(self):
        return self.shell("git", "config", "--get", "cost-blame.machine").stdout.strip()

    def answer_at_a_terminal(self, answers, *arguments):
        """Runs cost-blame as somebody at a keyboard would, and returns what it showed."""
        import pty
        main, other = pty.openpty()
        process = subprocess.Popen([sys.executable, TOOL, *arguments], cwd=self.folder.name,
                                   stdin=other, stdout=other, stderr=other, close_fds=True)
        os.close(other)
        os.write(main, answers.encode())
        shown = b""
        while True:
            try:
                part = os.read(main, 4096)
            except OSError:
                part = b""
            if not part:
                break
            shown += part
        process.wait(timeout=30)
        os.close(main)
        return shown.decode("utf-8", "replace")

    def test_asks_once_and_then_uses_it_everywhere(self):
        self.write("shop.py", SLOW_SHOP)
        self.assertNotIn("$", self.burn("shop.py").stderr)  # nobody to ask, nothing chosen
        self.assertEqual(self.chosen(), "")
        shown = self.answer_at_a_terminal("m7i.lage\nm7i.large\n", "shop.py")
        self.assertIn("Which machine does your code run on?", shown)
        self.assertIn("Did you mean m7i.large", shown)
        self.assertRegex(shown, r"cost-blame: \$[\d.,]+, from")
        self.assertEqual(self.chosen(), "m7i.large")
        self.assertNotIn("Which machine", self.answer_at_a_terminal("", "shop.py"))
        self.assertIn("m7i.large", self.burn("shop.py").stderr)
        self.assertIn("dollars", json.loads(self.burn("--json", "shop.py").stdout))
        self.write("shop.py", FAST_SHOP, commit=False)
        compared = self.burn("compare", "--yes", "shop.py")
        self.assertIn("In dollars: $", compared.stdout, compared.stderr)
        self.burn("--commits", "1", "--yes", "shop.py")
        self.assertTrue(self.map_data("shop.py")["dollarsAsked"])

    def test_enter_keeps_this_computer_and_none_means_no_dollars(self):
        self.write("shop.py", SLOW_SHOP)
        self.answer_at_a_terminal("\n", "machine")
        self.assertEqual(self.chosen(), load_tool().default_machine()[0])
        self.assertEqual(self.burn("machine", "none").returncode, 0)
        self.assertNotIn("$", self.burn("shop.py").stderr)
        self.assertNotIn("Which machine", self.answer_at_a_terminal("", "shop.py"))
        self.assertIn("there is no price", self.burn("machine", "abacus").stderr)
        self.assertEqual(self.chosen(), "none")
