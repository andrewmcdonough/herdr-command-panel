"""Runs index.py against sample transcripts in a temporary Claude home."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

INDEXER = Path(__file__).resolve().parent.parent / "mods/command-panel/index.py"


def record(value):
    # Claude Code writes compact JSON, and index.py matches on its exact bytes.
    return json.dumps(value, separators=(",", ":")) + "\n"


def prompt(text, cwd, branch="main"):
    return record({"parentUuid": None, "type": "user", "message": {"role": "user", "content": text},
                   "cwd": cwd, "gitBranch": branch})


def reply(cwd, branch="main"):
    return record({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Done."}]},
                   "cwd": cwd, "gitBranch": branch})


def command(name, args=""):
    return f"<command-name>{name}</command-name>\n<command-message>{name[1:]}</command-message>\n<command-args>{args}</command-args>"


class IndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.claude_home = self.root / "claude"
        self.app_home = self.root / "herdr-app"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-q", "--allow-empty", "-m", "Start")
        self.git("branch", "feature")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def write(self, session_id, *lines, project="project"):
        path = self.claude_home / "projects" / project / f"{session_id}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write("".join(lines))
        return path

    def index(self):
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.claude_home), "HERDR_APP_HOME": str(self.app_home)}
        result = subprocess.run([sys.executable, "-I", str(INDEXER)], env=env, capture_output=True, text=True, check=True)
        return {s["id"]: s for s in json.loads(result.stdout)["sessions"]}

    def test_a_renamed_session_carries_its_name(self):
        self.write("a", prompt("Fix the flaky spec", str(self.repo)),
                   record({"type": "custom-title", "customTitle": "412: Flaky spec", "sessionId": "a"}))
        session = self.index()["a"]
        self.assertEqual(session["name"], "412: Flaky spec")
        self.assertEqual(session["firstPrompt"], "Fix the flaky spec")

    def test_a_session_that_moves_into_a_worktree_keeps_where_it_started(self):
        worktree = self.root / "worktree"
        worktree.mkdir()
        self.write("a", prompt("Start here", str(self.repo)), reply(str(worktree), "feature"))
        session = self.index()["a"]
        self.assertEqual(session["cwd"], str(self.repo))
        self.assertEqual(session["lastCwd"], str(worktree))

    def test_a_session_whose_starting_folder_has_gone_is_marked(self):
        self.write("a", prompt("Work in a removed worktree", str(self.root / "gone")))
        self.assertTrue(self.index()["a"]["folderGone"])

    def test_a_session_whose_folder_exists_is_not_marked(self):
        self.write("a", prompt("Work here", str(self.repo)))
        self.assertFalse(self.index()["a"]["folderGone"])

    def test_a_branch_exists_only_while_the_repo_has_it(self):
        self.write("kept", prompt("On a branch", str(self.repo), "feature"))
        self.write("deleted", prompt("On a deleted branch", str(self.repo), "old-feature"))
        sessions = self.index()
        self.assertTrue(sessions["kept"]["branchExists"])
        self.assertFalse(sessions["deleted"]["branchExists"])

    def test_a_session_with_only_a_clear_is_left_out(self):
        self.write("a", prompt(command("/clear"), str(self.repo)))
        self.assertNotIn("a", self.index())

    def test_a_clear_does_not_count_as_the_first_prompt(self):
        self.write("a", prompt(command("/clear"), str(self.repo)), prompt("The real question", str(self.repo)))
        self.assertEqual(self.index()["a"]["firstPrompt"], "The real question")

    def test_other_commands_count_as_prompts(self):
        self.write("a", prompt(command("/review", "412"), str(self.repo)))
        self.assertEqual(self.index()["a"]["firstPrompt"], "/review 412")

    def test_injected_messages_do_not_count_as_prompts(self):
        self.write("a", prompt("<system-reminder>Be brief</system-reminder>", str(self.repo)),
                   prompt("What changed?", str(self.repo)))
        self.assertEqual(self.index()["a"]["firstPrompt"], "What changed?")

    def test_pr_links_are_counted(self):
        link = record({"type": "pr-link", "prNumber": 412, "prRepository": "owner/repo", "sessionId": "a"})
        self.write("a", prompt("Open a PR", str(self.repo)), link, link)
        self.assertEqual(self.index()["a"]["prs"], {"owner/repo#412": 2})

    def test_a_later_run_reads_what_was_added(self):
        self.write("a", prompt("First", str(self.repo)))
        self.assertIsNone(self.index()["a"]["name"])
        self.write("a", record({"type": "custom-title", "customTitle": "Named later", "sessionId": "a"}))
        self.assertEqual(self.index()["a"]["name"], "Named later")

    def test_a_partly_written_last_line_waits_for_the_next_run(self):
        path = self.write("a", prompt("First", str(self.repo)))
        title = record({"type": "custom-title", "customTitle": "Named", "sessionId": "a"})
        with open(path, "a") as f:
            f.write(title[:20])
        self.assertIsNone(self.index()["a"]["name"])
        with open(path, "a") as f:
            f.write(title[20:])
        self.assertEqual(self.index()["a"]["name"], "Named")


if __name__ == "__main__":
    unittest.main()
