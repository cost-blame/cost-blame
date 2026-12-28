"""That the repository is in order."""
import html
import os
import re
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

    def test_the_prompt_for_agents_is_the_same_on_the_website_and_in_the_readme(self):
        website = self.read("docs/index.html")
        website_prompt = website.split('<pre id="prompt" tabindex="0">')[1].split("</pre>")[0]
        self.assertIn("```text\n" + html.unescape(website_prompt) + "\n```", self.read("README.md"))

    def test_the_page_for_agents_shows_how_to_measure_every_language(self):
        for_agents = self.read("docs/for-agents.md")
        for command in ("app.py", "app.ts", "node app.js", "go run", "cargo run", "swift run", "app.kt",
                        "java -jar", "git-cost-blame read"):
            self.assertIn(command, for_agents)

    def test_every_tab_of_the_website_is_a_page_with_the_same_tabs_and_itself_marked(self):
        pages = ("index.html", "features.html", "servers.html", "install.html")
        links = ("./", "features.html", "servers.html", "install.html")
        for page, own_link in zip(pages, links):
            tabs = self.read(f"docs/{page}").split('<div class="tabs">')[1].split("</div>")[0]
            self.assertEqual(re.findall(r'href="([^"]*)"', tabs), list(links), page)
            self.assertEqual(re.findall(r'href="([^"]*)" aria-current="page"', tabs), [own_link], page)

    def read(self, path):
        with open(os.path.join(ROOT, path), encoding="utf-8") as source:
            return source.read()
