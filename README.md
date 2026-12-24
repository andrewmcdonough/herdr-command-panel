# Command panel for Herdr

A Cmd-K popup for [Herdr.app](https://herdr.dev) that finds any Claude Code session by its name or by its pull request. Type a session's name, a PR number or a few words of a PR's title. Press Enter to go to the session if it's running, or to resume it in a new tab if it isn't.

![The command panel](preview.png)

## What it does

- Lists every Claude Code session on this computer in which you typed something. Running sessions come first, then the rest, newest first. A `/clear` or `/compact` on its own doesn't count as typing something.
- Matches what you type against the session's name, its PRs' numbers, titles and branches, its git branch, its folder and the last thing you typed in it. `412`, `#412` and `checkout retries` all find the session above.
- Marks running sessions with their status colour and the word `live`.
- Shows each session's folder, branch and main PR, with `+N` when it has more PRs. The folder is the one the session ended up in, such as a worktree it moved into. The branch shows only while it still exists. A merged or closed PR says so and shows dimmer.

| Key | Action |
|---|---|
| Cmd-K | Open or close the panel |
| ↑ ↓, Ctrl-N / Ctrl-P, Ctrl-J / Ctrl-K, scroll wheel | Move the selection |
| Enter, or click the selected row | Go to the running session, or resume it with `claude --resume` in a new tab in its folder |
| Cmd-Enter | Open the session's main PR in your browser |
| Cmd-C, with no text selected in the search box | Copy a command that resumes the session in a terminal: `cd <folder> && claude --resume <id>` |
| Esc | Close |

## Where the PRs come from

Claude Code records a `pr-link` in a session's transcript whenever a PR turns up in that session. The panel reads those links and asks `gh` for each PR's title, branch and state.

Claude Code links every PR that a `gh` command prints, so a session can carry PRs it never worked on. The panel treats a PR as the session's own when the session's name contains its number, or when the PR's branch is the session's branch. The panel shows those PRs in the accent colour and ranks them higher in search. Other linked PRs still match, but they rank lower and show dimmer. Naming a session after its PR, such as `412: Checkout retries`, is the most reliable way to tie the two together.

## Requirements

- Herdr.app. Built and tested on 0.1.21.
- Claude Code, with `claude` on your shell's `PATH`. Tested on 2.1.353. Older versions may not write the session names, PR links or running-session files the panel reads.
- Python 3.8 or later as `python3`, with no extra packages. On a Mac, the Python that comes with Apple's command line tools (`xcode-select --install`) is enough.
- The [GitHub CLI](https://cli.github.com) (`gh`), signed in, for PR titles. The panel works without it, but then it shows PR numbers only.

## Install

Ask the agent in your Herdr window to add the mod from this repo, or do it by hand:

1. Copy the mod into `~/.config/herdr-app/mods/command-panel/`, with `mod.json` first. Keep the folder name: the panel finds `index.py` by it. Herdr docks a mod it finds without a `mod.json` into your layout.

   ```sh
   mkdir ~/.config/herdr-app/mods/command-panel
   cp mods/command-panel/mod.json ~/.config/herdr-app/mods/command-panel/
   cp mods/command-panel/index.py mods/command-panel/main.js ~/.config/herdr-app/mods/command-panel/
   ```

2. Add the two `cmd-k` lines from this repo's `keys.json` to the `global` and `terminal` sections of `~/.config/herdr-app/keys.json`. To use another key, change it there. Herdr stops updating a `keys.json` you have edited, so if this is your first edit, new default shortcuts in later Herdr releases won't be added for you.
3. Run `herdr-app check ~/.config/herdr-app/mods/command-panel`.

Press Cmd-K to open the panel.

## What it reads, runs and writes

- It reads the transcripts in `~/.claude/projects`, or in `$CLAUDE_CONFIG_DIR/projects` if you set that, and the running-session files in `~/.claude/sessions`.
- It runs `python3`, `gh`, `git`, `hc` and `test`, plus `open` or `xdg-open` for Cmd-Enter.
- It sends nothing anywhere except the `gh` calls to GitHub, which list the PRs of repos your sessions linked to.
- It writes its cache to `~/.config/herdr-app/data/command-panel/`. Delete that folder to rebuild it.

`index.py` builds the cache. The first run reads every transcript; later runs read only what Claude Code has added since. A month of heavy use, 1.7 GB of transcripts, took about 2 seconds the first time and under 0.1 seconds after that. The panel shows the list first and fetches PR titles in the background, because `gh` can take several seconds. It lists each repo's PRs at most every 15 minutes.

## Limits

- It only finds sessions on the computer Herdr runs on. Sessions on other machines that Herdr is connected to don't appear.
- It covers Claude Code only.
- Claude Code deletes transcripts after 30 days by default. Set `cleanupPeriodDays` in Claude Code's settings to keep them longer.
- A session whose starting folder no longer exists, such as a removed worktree, can't be resumed. The panel greys these sessions out and lists them last. Pressing Enter on one shows an error with the resume command.

## Tests

The tests run `index.py` against sample transcripts in a temporary folder. They need Python and `git`, and nothing else.

```sh
python3 -m unittest discover -s tests
```

## Licence

MIT. See [LICENSE](LICENSE).
