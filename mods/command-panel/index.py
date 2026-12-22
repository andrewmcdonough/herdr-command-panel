"""Indexes Claude Code sessions for the command panel and prints them as JSON.

python3 index.py         reads the transcripts that changed since the last run
python3 index.py --prs   also fetches PR titles and branches with gh
"""

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
PROJECTS = CLAUDE_HOME / "projects"
DATA = Path(os.environ.get("HERDR_APP_HOME") or HOME / ".config/herdr-app") / "data/command-panel"
INDEX = DATA / "index.json"
PRS = DATA / "prs.json"
VERSION = 2

PR_LIST_MAX_AGE = 15 * 60
PR_LIST_LIMIT = 400
PR_LOOKUPS_PER_RUN = 40

TITLE_RECORDS = (b'{"type":"custom-title"', b'{"type":"ai-title"', b'{"type":"last-prompt"')
PR_RECORD = b'{"type":"pr-link"'
TYPED_PROMPT = b'"message":{"role":"user","content":"'
BRANCH = re.compile(rb'"gitBranch":"([^"]*)"')
CWD = re.compile(rb'"cwd":"((?:[^"\\]|\\.)*)"')
CWD_KEY = b'"cwd":"'
# Commands that start a session afresh rather than say what it is for.
NOT_PROMPTS = ("/clear", "/compact")
NOT_TYPED = ("Another Claude session", "This session is being continued", "Stop hook feedback",
             "Caveat:", "[Request interrupted", "# AGENTS.md instructions")


def load(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value))
    tmp.replace(path)


def typed_prompt(text):
    """What the person typed, or None for what a tool or hook injected as a user message."""
    s = text.lstrip()
    command = re.match(r"<command-name>([^<]*)</command-name>", s)
    if command:
        if command[1].strip() in NOT_PROMPTS:
            return None
        args = re.search(r"<command-args>([^<]*)</command-args>", s)
        return " ".join(filter(None, [command[1].strip(), args and args[1].strip()]))
    if re.match(r"<[a-z_-]+[\s>]", s) and not s.startswith("<pasted_content"):
        return None
    if s.startswith(NOT_TYPED):
        return None
    s = re.sub(r"</?pasted_content[^>]*>", " ", s).strip()
    return s[:300] or None


def new_session(path):
    return {"id": path.stem, "cwd": None, "lastCwd": None, "branch": None, "name": None, "aiTitle": None,
            "firstPrompt": None, "lastPrompt": None, "prs": {}, "offset": 0}


def read_from(path, session, offset):
    """Folds the records from offset onwards into session. Stops at a partly written last line."""
    with open(path, "rb") as f:
        f.seek(offset)
        for line in f:
            if not line.endswith(b"\n"):
                break
            offset += len(line)
            # A record's cwd follows its message, so search from the end of long tool results.
            at = line.rfind(CWD_KEY)
            if at >= 0 and (m := CWD.match(line, at)):
                session["lastCwd"] = json.loads(b'"' + m[1] + b'"')
                session["cwd"] = session["cwd"] or session["lastCwd"]
            if line.startswith(PR_RECORD):
                record = json.loads(line)
                key = f'{record["prRepository"]}#{record["prNumber"]}'
                session["prs"][key] = session["prs"].get(key, 0) + 1
            elif line.startswith(TITLE_RECORDS):
                record = json.loads(line)
                kind = record["type"]
                if kind == "custom-title":
                    session["name"] = record.get("customTitle") or session["name"]
                elif kind == "ai-title":
                    session["aiTitle"] = record.get("aiTitle") or session["aiTitle"]
                else:
                    session["lastPrompt"] = (record.get("lastPrompt") or "")[:300] or session["lastPrompt"]
            elif TYPED_PROMPT in line:
                if m := BRANCH.search(line):
                    session["branch"] = m[1].decode() or session["branch"]
                if not session["firstPrompt"]:
                    content = json.loads(line).get("message", {}).get("content")
                    if isinstance(content, str):
                        session["firstPrompt"] = typed_prompt(content)
    session["offset"] = offset


def index_sessions():
    index = load(INDEX, {})
    if index.get("version") != VERSION:
        index = {"version": VERSION, "sessions": {}}
    old = index["sessions"]
    sessions = {}
    for path in PROJECTS.glob("*/*.jsonl"):
        try:
            stat = path.stat()
        except OSError:
            continue
        key = str(path)
        session = old.get(key)
        unchanged = session and session["mtime"] == stat.st_mtime and session["size"] == stat.st_size
        if not unchanged:
            # Transcripts only grow, so a bigger file is read from where the last run stopped.
            appended = session and stat.st_size >= session["offset"]
            if not appended:
                session = new_session(path)
            read_from(path, session, session["offset"])
            session["mtime"], session["size"] = stat.st_mtime, stat.st_size
        sessions[key] = session
    index["sessions"] = sessions
    save(INDEX, index)
    return list(sessions.values())


def gh(args):
    """Runs gh and parses its JSON, or returns None when gh is missing, signed out or fails."""
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else None


def describe(pr):
    return {"title": pr["title"], "branch": pr["headRefName"], "state": pr["state"].lower()}


def refresh_prs(sessions):
    cache = load(PRS, {"listed": {}, "prs": {}})
    wanted = {key for s in sessions for key in s["prs"]}
    repos = {key.split("#")[0] for key in wanted}
    now = time.time()
    for repo in repos:
        if now - cache["listed"].get(repo, 0) < PR_LIST_MAX_AGE:
            continue
        listed = gh(["pr", "list", "-R", repo, "--state", "all", "--limit", str(PR_LIST_LIMIT),
                     "--json", "number,title,headRefName,state"])
        if listed is not None:
            cache["prs"].update({f"{repo}#{pr['number']}": describe(pr) for pr in listed})
            cache["listed"][repo] = now
    # PRs older than the list reaches.
    missing = sorted(key for key in wanted if key not in cache["prs"])
    for key in missing[:PR_LOOKUPS_PER_RUN]:
        repo, number = key.split("#")
        pr = gh(["pr", "view", number, "-R", repo, "--json", "number,title,headRefName,state"])
        if pr:
            cache["prs"][key] = describe(pr)
    save(PRS, cache)
    return cache["prs"]


def local_branches(folder):
    """The branches of the repo checked out in folder, or an empty set when it has gone."""
    if not (folder and os.path.isdir(folder)):
        return set()
    try:
        result = subprocess.run(["git", "-C", folder, "for-each-ref", "--format=%(refname:short)", "refs/heads"],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return set(result.stdout.split()) if result.returncode == 0 else set()


def worth_listing(session):
    return bool(session["name"] or session["aiTitle"] or session["firstPrompt"])


def main():
    sessions = [s for s in index_sessions() if worth_listing(s)]
    folders = sorted({s["lastCwd"] for s in sessions if s["branch"] and s["lastCwd"]})
    with ThreadPoolExecutor(max_workers=8) as pool:
        branches = dict(zip(folders, pool.map(local_branches, folders)))
    for s in sessions:
        # cwd is where the session started, which is where claude --resume finds it.
        s["folderGone"] = not (s["cwd"] and os.path.isdir(s["cwd"]))
        s["branchExists"] = bool(s["branch"]) and s["branch"] in branches.get(s["lastCwd"], set())
    prs = refresh_prs(sessions) if "--prs" in sys.argv else load(PRS, {}).get("prs", {})
    for s in sessions:
        del s["offset"]
    json.dump({"claudeHome": str(CLAUDE_HOME), "sessions": sessions, "prs": prs}, sys.stdout)


if __name__ == "__main__":
    main()
