"""adapters/claude-code/install.sh: the orchestrator's rules ship as the `ai-team` skill, loaded
when the user asks for the protocol, a task is in progress or the repository's config says
`protocol: true`, and the block older versions injected into
~/.claude/CLAUDE.md is removed with the rest of that user-owned file left as it was."""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest

from helpers import REPO_ROOT

INSTALL = os.path.join(REPO_ROOT, "adapters", "claude-code", "install.sh")
OPEN = "<!-- ai-team:orchestrator -->"
CLOSE = "<!-- /ai-team:orchestrator -->"
BLOCK = OPEN + "\n# ai-team -- orchestrator\n\nrules of an older install\n" + CLOSE + "\n"
HEAD = "<!-- dotfiles:import -->\n@/somewhere/CLAUDE.md\n<!-- /dotfiles:import -->\n"
TAIL = "## This machine\n\n- Brain: /somewhere/Brain\n"


class InstallClaudeCode(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ai-team-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.claude = os.path.join(self.home, ".claude")
        self.claude_md = os.path.join(self.claude, "CLAUDE.md")

    def install(self):
        env = dict(os.environ, HOME=self.home)
        env.pop("AI_TEAM_ROOT", None)
        done = subprocess.run(["bash", INSTALL], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def write_claude_md(self, text):
        os.makedirs(self.claude, exist_ok=True)
        with open(self.claude_md, "w") as handle:
            handle.write(text)
        os.chmod(self.claude_md, 0o600)

    def read_claude_md(self):
        with open(self.claude_md) as handle:
            return handle.read()

    def test_the_orchestrator_rules_install_as_a_skill(self):
        self.install()
        with open(os.path.join(self.claude, "skills", "ai-team", "SKILL.md")) as handle:
            text = handle.read()
        self.assertTrue(text.startswith("---\nname: ai-team\n"), text[:80])
        self.assertIn("~/.claude/skills/_shared/scripts/ai-team", text)
        with open(os.path.join(self.claude, ".ai-team-manifest")) as handle:
            self.assertIn("skills/ai-team", handle.read().split())

    def test_the_design_skill_installs_and_is_listed_and_named_in_the_summary(self):
        out = self.install()
        with open(os.path.join(self.claude, "skills", "ai-team-design", "SKILL.md")) as handle:
            text = handle.read()
        self.assertTrue(text.startswith("---\nname: ai-team-design\n"), text[:80])
        for named in ("skills/_shared/design-format.md", "skills/_shared/scripts/ai-team"):
            self.assertIn("~/.claude/" + named, text)
            self.assertTrue(os.path.isfile(os.path.join(self.claude, named)), named)
        with open(os.path.join(self.claude, ".ai-team-manifest")) as handle:
            self.assertIn("skills/ai-team-design", handle.read().split())
        self.assertIn("~/.claude/skills/ai-team-design/", out.split("Installation complete!")[1])

    def test_a_home_without_claude_md_gets_none(self):
        self.install()
        self.assertFalse(os.path.exists(self.claude_md))

    def test_the_old_block_is_removed_and_the_rest_survives(self):
        cases = {
            "between two foreign sections": (HEAD + "\n" + BLOCK + "\n" + TAIL, HEAD + "\n" + TAIL),
            "last in the file": (HEAD + "\n" + BLOCK, HEAD),
            "first in the file": (BLOCK + "\n" + TAIL, TAIL),
            "the whole file": (BLOCK, ""),
        }
        for name, (before, after) in cases.items():
            with self.subTest(name):
                self.write_claude_md(before)
                self.install()
                self.assertEqual(self.read_claude_md(), after)
                self.assertEqual(stat.S_IMODE(os.stat(self.claude_md).st_mode), 0o600)

    def test_a_file_without_the_block_is_not_rewritten(self):
        text = HEAD + "\n" + TAIL
        self.write_claude_md(text)
        os.utime(self.claude_md, ns=(1_000_000_000, 1_000_000_000))
        self.install()
        self.install()
        self.assertEqual(self.read_claude_md(), text)
        self.assertEqual(os.stat(self.claude_md).st_mtime_ns, 1_000_000_000)

    def test_an_unclosed_block_leaves_the_file_as_it_was(self):
        text = HEAD + "\n" + OPEN + "\nrules of an older install\n\n" + TAIL
        self.write_claude_md(text)
        out = self.install()
        self.assertEqual(self.read_claude_md(), text)
        self.assertIn("unbalanced", out)


if __name__ == "__main__":
    unittest.main()
