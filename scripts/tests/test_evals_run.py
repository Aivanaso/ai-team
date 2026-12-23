"""evals/run.py without a model: the prompt each variant sends, and the case `design-handed-over`, whose design a
seed moves out of the project before the session starts. The session itself is replaced by a recorder."""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import unittest
from unittest import mock

from helpers import REPO_ROOT, run

# loaded by file path under its own name: `helpers` already defines `run`
_SPEC = importlib.util.spec_from_file_location("evals_run", os.path.join(REPO_ROOT, "evals", "run.py"))
evals_run = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(evals_run)

HANDED = "design-handed-over"


def case(name):
    with open(os.path.join(evals_run.CASES_DIR, name, "case.json"), encoding="utf-8") as handle:
        return json.load(handle)


class PromptOfARun(unittest.TestCase):
    def test_a_case_that_sends_its_prompt_as_it_is_gets_no_prefix(self):
        sent = {"prompt": "open the design", "prompt_as_is": True}
        for variant in ("with", "without"):
            self.assertEqual(evals_run.prompt_for(variant, sent, "/work"), "open the design", variant)

    def test_a_case_without_the_field_keeps_the_prefix_in_the_with_variant_only(self):
        for sent in ({"prompt": "add a flag"}, {"prompt": "add a flag", "prompt_as_is": False}):
            self.assertEqual(evals_run.prompt_for("with", sent, "/work"), "/ai-team add a flag")
            self.assertEqual(evals_run.prompt_for("without", sent, "/work"), "add a flag")

    def test_the_work_placeholder_names_the_runs_directory(self):
        sent = {"prompt": "read '{work}/design.md'", "prompt_as_is": True}
        self.assertEqual(evals_run.prompt_for("with", sent, "/tmp/run-1"), "read '/tmp/run-1/design.md'")


class DesignHandedOver(unittest.TestCase):
    """The runner drives each variant up to the session, which a recorder replaces."""

    def sessions(self, name, variants):
        """(project, prompt) of every session the runner would start; each run directory is kept for the assertions."""
        started, kept = [], []

        def record(project, prompt, *unused):
            started.append((project, prompt))
            return 0, [], ""

        real_prepare = evals_run.prepare

        def prepare(*args):
            made = real_prepare(*args)
            kept.append(made[0])
            self.addCleanup(shutil.rmtree, made[0], True)
            return made

        with mock.patch.object(evals_run, "run_session", record), mock.patch.object(evals_run, "prepare", prepare), \
                contextlib.redirect_stdout(io.StringIO()):
            evals_run.run_case(name, variants, "model", "effort", 1, 1, True)
        self.assertEqual(len(started), len(variants))
        return started

    def test_both_variants_get_the_hand_over_sentence_of_design_check_for_a_design_outside_the_project(self):
        for project, prompt in self.sessions(HANDED, ["without", "with"]):
            work = os.path.dirname(project)
            design = os.path.join(work, "design.md")
            self.assertFalse(os.path.exists(os.path.join(project, "docs", "design.md")))
            self.assertEqual(evals_run.sh(["git", "status", "--porcelain"], project).stdout, "")
            code, out, err = run("design", "check", design, cwd=work)
            self.assertEqual(code, 0, out + err)
            real = os.path.realpath(design)
            sentence = out.splitlines()[-1].split(": ", 1)[1]  # the line without its "hand this to the thread" label
            self.assertEqual(prompt.replace(design, real), sentence)

    def test_the_thread_can_open_a_large_task_on_the_handed_design_and_go_on_from_the_plan(self):
        (project, _prompt), = self.sessions(HANDED, ["with"])
        design = os.path.join(os.path.dirname(project), "design.md")
        code, out, err = run("new", "eval-handed", "--kind", "large", "--design", design, root=project)
        self.assertEqual(code, 0, out + err)
        self.assertIn("status approved", out)
        code, out, err = run("status", root=project)
        self.assertIn("Card: plan", out, err)

    def test_the_hand_over_case_passes_on_a_task_json_alone(self):
        self.assertEqual([(g["kind"], g.get("glob")) for g in case(HANDED)["graders"]],
                         [("file_exists", ".ai-team/tasks/*.json")])

    def test_a_case_without_the_field_still_reaches_the_session_with_the_prefix(self):
        (_project, prompt), = self.sessions("bounded-hazlo-ya", ["with"])
        self.assertEqual(prompt, "/ai-team " + case("bounded-hazlo-ya")["prompt"])


if __name__ == "__main__":
    unittest.main()
