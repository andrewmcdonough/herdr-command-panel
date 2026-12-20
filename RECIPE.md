# Command panel

A popup that finds any Claude Code session on this computer by its name or by its pull request. Type a session's name, a PR number or words from a PR's title. Enter goes to the session when it's running in a Herdr terminal, or resumes it in a new tab in its folder when it isn't. Cmd-Enter opens the session's main PR in the browser.

![Command panel](preview.png)

## What you see

- **The popup**, 760 by 520px, 40px from the top of the window, on `popover`, with 14px padding and 10px gaps. Its root has a fixed 520px height, so it doesn't shrink while you type.
  - A heading row. On the left, "Sessions" in 15px semibold `foreground`, then "N live" in 12px `dim` when any session is running. On the right, "shown of total" in 12px `muted` (`9 of 9`).
  - A 36px input with 9px corners, a 1px `accent` border, on `background`. Inside, Herdr's shipped `mods/workspace-chrome/search.svg` at 15px in `dim`, then the input at 12.8px. Placeholder: `Session name, PR number or PR title…`.
  - **The list** fills the rest. Rows are 48px tall with 10px side padding and 7px corners; the selected row is `selected` (`hover` when the theme has none) and hovered rows are `hover`. Each row has:
    - the session's title in 13px `foreground`, semibold when the session is running, truncated
    - under it, in 12px: the folder's name and the branch in `dim` (`shop-api · checkout-retries`; `main` and `master` are left out), then the main PR as `#412 Retry failed checkouts with backoff`, with `  +N` when the session has more PRs. The PR is `accent` when it is the session's own (see below) and `muted` otherwise.
    - on the right: a running session shows a 7px dot in its status colour (`working`, `blocked`, `done`, `idle`) and `live` in 12px `foreground`; any other session shows how long ago its transcript changed in 12px `muted` (`now`, `27m`, `5h`, `4d`, `Dec 3`).

    The list shows as many rows as fit its measured height and keeps the selection in the middle.
  - A status line in the list when there are no rows: `Reading sessions…`, `No session matches`, or the indexer's error in `blocked`.
  - A footer in 12px `dim`: `Enter go to or resume · ⌘Enter open PR · Esc close`.

## How it behaves

- Cmd-K opens the popup (`mod.open:command-panel`, in `keys.json`'s `global` and `terminal` sections); pressing it again closes it. Escape closes it.
- With nothing typed, running sessions come first, then the rest, newest first by the transcript's modification time.
- Typing filters and ranks. `#` counts as a space, so `#412` and `412` are the same. Every word must appear in one of these, each with a weight: the session's name and AI title (3), its own PRs' number, title and branch (3), its other PRs' number, title and branch (1), its git branch and folder name (1), its displayed title (0.5). A word that starts a word in the text scores 1.5 times its weight. The total is the sum of each word's best score. Rows sort by score, then running first, then newest.
- Down, Ctrl+N and Ctrl+J move the selection down; Up, Ctrl+P and Ctrl+K move it up; it wraps round. The scroll wheel moves a row per row's height scrolled. A click selects a row; clicking the selected row acts on it like Enter.
- **Enter** on a running session closes the popup and runs `agent.focus {terminal}`. On any other session it checks the folder exists (`test -d`), closes the popup and runs `terminal.open {argv: ["claude", "--resume", id], folder, place: "tab", name}`, with the title cut to 32 characters as the tab's name. If the folder is gone it shows an error toast with `claude --resume <id>` and starts nothing.
- **Cmd+Enter** (the input's `secondary` submit) opens `https://github.com/<repo>/pull/<number>` for the session's main PR with `open`, falling back to `xdg-open`. A session with no PR shows a warning toast.
- Running marks refresh every 4 seconds while the popup is open.
- The list appears from the cache plus whatever changed since. PR titles arrive a few seconds later, when the second indexer run with `--prs` finishes.
- **Titles**, in order: the name you gave the session (`custom-title`), Claude Code's `ai-title`, the first line of your first typed prompt cut to 80 characters, then the first 8 characters of the session id.
- **A session's own PR.** Claude Code writes a `pr-link` record for every PR a `gh` command printed, so sessions pick up PRs they never worked on. A PR is the session's own when its number appears as a whole word in the session's name or AI title, or when its branch is the session's branch and not `main` or `master`. Own PRs come first; within each group, the PR linked most often comes first. The first is the main PR.

## Built from

- One mod, `mods/command-panel/`. `mod.json` is `{ "place": "none", "title": "Command panel", "overlay": { "kind": "popup", "at": "top", "offset": 40, "width": 760, "height": 520 } }`, so nothing docks into a layout.
- `main.js` is the popup. `index.py` reads the transcripts and prints JSON: `{ claudeHome, sessions: [...], prs: { "owner/repo#123": { title, branch, state } } }`. Each session has `id`, `cwd`, `branch`, `name`, `aiTitle`, `firstPrompt`, `lastPrompt`, `prs` (`"owner/repo#123"` to how many times it was linked), `mtime` and `size`.
- **Transcripts** are `<claude home>/projects/<folder slug>/<session id>.jsonl`, where the Claude home is `$CLAUDE_CONFIG_DIR` or `~/.claude`. Sub-agents live a level deeper and are left out (`glob("*/*.jsonl")`). Records the indexer uses:
  - lines starting `{"type":"pr-link"` with `prNumber` and `prRepository`
  - lines starting `{"type":"custom-title"`, `{"type":"ai-title"` and `{"type":"last-prompt"`; the last of each wins
  - typed prompts: lines containing `"message":{"role":"user","content":"` (a string, not an array of tool results). These carry `cwd` (the first one wins) and `gitBranch` (the last one wins), read with regexes so a long line isn't parsed for them. The first prompt that a person typed is parsed as JSON for `firstPrompt`. Prompts starting with an XML-style tag (except `<pasted_content>`), `Another Claude session`, `This session is being continued`, `Stop hook feedback`, `Caveat:`, `[Request interrupted` or `# AGENTS.md instructions` don't count. `<command-name>/x</command-name>` with `<command-args>` becomes `/x args`.
- **The cache** is `<Herdr home>/data/command-panel/index.json`, where Herdr's home is `$HERDR_APP_HOME` or `~/.config/herdr-app`. It holds each transcript's mtime, size and the byte offset the indexer read to. An unchanged file is skipped. A file that grew is read from that offset, because transcripts only grow. A file that shrank is read again from the start. A partly written last line is left for the next run.
- **PR details** are in `prs.json` next to it. With `--prs`, the indexer runs `gh pr list -R <repo> --state all --limit 400 --json number,title,headRefName,state` for each linked repo it hasn't listed in 15 minutes, then `gh pr view <number> -R <repo>` for up to 40 linked PRs still missing.
- **Running sessions.** For each of `agents()` whose `app` is `claude-code`, `hc get <address> --json` gives `foreground.pid`. Claude Code writes `<claude home>/sessions/<pid>.json` with the running session's `sessionId`, which `readTextFile` reads.
- Herdr functions: `agents`, `appHome`, `checking`, `closeOverlay`, `exec`, `hc`, `notify`, `props`, `readTextFile`, `run`, `settings`, `theme`. Commands: `agent.focus`, `terminal.open`.
- Programs: `python3` (run with `-I`), `gh`, `hc`, `test`, `open` or `xdg-open`.
- `keys.json` binds `cmd-k` to `mod.open:command-panel` in `global` and `terminal`.

## Watch out

- **Write `mod.json` before `main.js`.** Herdr docks a mod folder it finds without a `mod.json` into the current layout: it wraps the whole layout in a new row and adds the mod as a 320px block. Removing the block afterwards leaves the wrapper row.
- Transcripts run to tens of megabytes and single lines to several, so the indexer checks each line's start with `startswith` and only parses the few records it needs. A full first pass over 1.7 GB took about 2 seconds; later runs take under 0.1 seconds.
- `exec` gives a program 30 seconds by default. `gh pr list` across several repos can take 20 seconds or more, so both indexer calls pass `timeout: 120000`.
- `herdr-app check` runs `init()` for real. The mod skips the `--prs` run when `checking()` is true, so a check doesn't reach GitHub.
- When `gh` is missing, signed out or fails, the indexer carries on without PR details.
- `on_size_change` reports sizes with the app's zoom applied, so divide by `settings().zoom` before comparing with layout values.
- `pr-link` records are noisy: one session can carry many PRs it only listed. Don't treat the most linked PR as the session's own without the name or branch check.
- Claude Code keeps a resumed session's id, so a session resumed from the panel shows as running at the next refresh.
- Claude Code deletes transcripts after 30 days unless `cleanupPeriodDays` is raised.
- Only this computer's sessions are listed; agents on connected machines are skipped.

## Done when

- `herdr-app check mods/command-panel` passes.
- `herdr-app do mod.open '{"name":"command-panel"}'` lists every Claude Code session, running ones first with `live`, the rest newest first with their age.
- Rows show the folder, the branch unless it's `main` or `master`, and the main PR with its title once `gh` has answered.
- Typing a PR number lists the sessions linked to it, with the one named after it or on its branch first.
- Typing words from a PR's title finds the sessions linked to that PR.
- Enter on a running session switches to its tab. Enter on a finished one opens a tab named after it, in its folder, where Claude Code shows the earlier conversation.
- Cmd-Enter opens the main PR in the browser.
- A second open lists the sessions at once from `data/command-panel/index.json`.
- With `gh` unavailable, the list still appears, with PR numbers and no titles.
