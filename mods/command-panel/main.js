// Cmd-K: find a Claude Code session by its name or its PR, then go to it or resume it.
import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { agents, appHome, checking, closeOverlay, exec, hc, notify, props, readTextFile, run, settings, theme } from "herdr";

const INDEXER = () => `${appHome()}/mods/command-panel/index.py`;
const DEFAULT_BRANCHES = ["main", "master"];
const ROW = 48;
const HEIGHT = 520;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function ago(seconds) {
  const s = Math.max(0, Date.now() / 1000 - seconds);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)}d`;
  const d = new Date(seconds * 1000);
  return `${MONTHS[d.getMonth()]} ${d.getDate()}`;
}

const basename = (p) => (p ?? "").replace(/\/+$/, "").replace(/^.*\//, "");
const firstLine = (text) => (text ?? "").split("\n").map((l) => l.trim()).find(Boolean) ?? "";
const shellQuote = (s) => `'${s.replace(/'/g, "'\\''")}'`;
const clip = (s, n) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);

// Claude Code links every PR a gh command printed, so a session can carry PRs it never worked
// on. A PR counts as the session's own when its number is in the session's name or its branch
// is the session's branch; otherwise the most often linked PR comes first.
function rankPrs(session, details) {
  const name = `${session.name ?? ""} ${session.aiTitle ?? ""}`;
  const prs = Object.entries(session.prs).map(([key, count]) => {
    const [repo, number] = key.split("#");
    const pr = { repo, number, count, ...(details[key] ?? {}) };
    const namedAfter = new RegExp(`\\b${number}\\b`).test(name);
    const onItsBranch = Boolean(pr.branch && pr.branch === session.branch && !DEFAULT_BRANCHES.includes(pr.branch));
    pr.own = namedAfter || onItsBranch;
    return pr;
  });
  return prs.sort((a, b) => b.own - a.own || b.count - a.count);
}

function toEntry(session, details) {
  const prs = rankPrs(session, details);
  const title = session.name || session.aiTitle || clip(firstLine(session.firstPrompt), 80) || session.id.slice(0, 8);
  const prText = (pr) => `${pr.number} ${pr.title ?? ""} ${pr.branch ?? ""}`.toLowerCase();
  return {
    ...session,
    title,
    prs,
    // Where the session ended up, which for many is a worktree it moved into.
    project: basename(session.lastCwd ?? session.cwd),
    // What each search word is matched against, strongest first.
    fields: [
      [3, `${session.name ?? ""} ${session.aiTitle ?? ""}`.toLowerCase()],
      [3, prs.filter((pr) => pr.own).map(prText).join(" ")],
      [1, prs.filter((pr) => !pr.own).map(prText).join(" ")],
      [1, `${session.branch ?? ""} ${basename(session.cwd)} ${basename(session.lastCwd)}`.toLowerCase()],
      [0.5, title.toLowerCase()],
      [0.5, (session.lastPrompt ?? "").toLowerCase()],
    ],
  };
}

function score(entry, words) {
  let total = 0;
  for (const word of words) {
    const best = Math.max(0, ...entry.fields.map(([weight, text]) => {
      const at = text.indexOf(word);
      if (at < 0) return 0;
      const startsWord = at === 0 || /[^a-z0-9]/.test(text[at - 1]);
      return weight * (startsWord ? 1.5 : 1);
    }));
    if (!best) return 0;
    total += best;
  }
  return total;
}

// Which sessions run in a Herdr terminal on this computer: Claude Code writes
// <claude home>/sessions/<pid>.json with its session id, and hc gives each terminal's
// foreground pid.
async function liveSessions(claudeHome) {
  if (!claudeHome) return {};
  const live = {};
  await Promise.all(agents().filter((a) => a.app === "claude-code").map(async (a) => {
    try {
      const r = await hc(["get", a.address, "--json"]);
      const pid = JSON.parse(r.stdout)?.foreground?.pid;
      const state = pid && JSON.parse((await readTextFile(`${claudeHome}/sessions/${pid}.json`)) ?? "null");
      if (state?.sessionId) live[state.sessionId] = { terminal: a.address, status: a.status, where: `${a.space_name} / ${a.tab_name}` };
    } catch {}
  }));
  return live;
}

export default class CommandPanel extends View {
  init(_props, cx) {
    this.query = "";
    this.at = 0;
    this.entries = null;
    this.live = {};
    this.input = InputState.new({ placeholder: "Session name, PR number or PR title…" });
    this.input.on("change", (_e, cx) => { this.query = this.input.value(); this.at = 0; cx.notify(); });
    this.input.on("submit", (e, cx) => this.submit(e?.secondary ? "pr" : "open", cx));
    this.input.focus();
    cx.timer.after(400, () => this.input.focus());
    cx.spawn(async (cx) => {
      await this.load([], cx);
      this.live = await liveSessions(this.claudeHome);
      cx.notify();
      // gh is slow, so PR titles arrive after the list shows.
      if (!checking()) await this.load(["--prs"], cx);
    });
    cx.timer.every(4000, (cx) => {
      cx.spawn(async (cx) => {
        const next = await liveSessions(this.claudeHome);
        if (JSON.stringify(next) !== JSON.stringify(this.live)) { this.live = next; cx.notify(); }
      });
    });
  }

  async load(args, cx) {
    try {
      const r = await exec("python3", ["-I", INDEXER(), ...args], { timeout: 120000 });
      if (r.code !== 0) throw new Error(r.stderr.trim().split("\n").pop() || `index.py exited ${r.code}`);
      const { claudeHome, sessions, prs } = JSON.parse(r.stdout);
      this.claudeHome = claudeHome;
      this.entries = sessions.map((s) => toEntry(s, prs));
      this.error = null;
    } catch (e) {
      this.error = String(e?.message ?? e);
    }
    cx.notify();
  }

  rows() {
    if (!this.entries) return [];
    const words = this.query.toLowerCase().replace(/#/g, " ").split(/\s+/).filter(Boolean);
    const isLive = (e) => (this.live[e.id] ? 1 : 0);
    const isGone = (e) => (e.folderGone && !this.live[e.id] ? 1 : 0);
    if (!words.length) return this.entries.slice().sort((a, b) => isGone(a) - isGone(b) || isLive(b) - isLive(a) || b.mtime - a.mtime);
    return this.entries
      .map((e) => ({ e, score: score(e, words) }))
      .filter((x) => x.score > 0)
      .sort((a, b) => isGone(a.e) - isGone(b.e) || b.score - a.score || isLive(b.e) - isLive(a.e) || b.e.mtime - a.e.mtime)
      .map((x) => x.e);
  }

  close() {
    closeOverlay(props()?.overlay);
  }

  // how: "open" goes to a running session or resumes it in a new tab; "pr" opens its PR.
  submit(how, cx) {
    const entry = this.rows()[this.at];
    if (!entry) return;
    if (how === "pr") {
      const pr = entry.prs[0];
      if (!pr) return notify({ title: "No PR linked to this session", level: "warning", timeout: 3000 });
      this.close();
      const url = `https://github.com/${pr.repo}/pull/${pr.number}`;
      // open on macOS, xdg-open on Linux.
      return exec("open", [url]).catch(() => exec("xdg-open", [url]));
    }
    const live = this.live[entry.id];
    if (live) { this.close(); return run("agent.focus", { terminal: live.terminal }); }
    cx.spawn(async () => {
      const folderExists = entry.cwd && (await exec("test", ["-d", entry.cwd])).code === 0;
      if (!folderExists) {
        return notify({ title: "That session's folder is gone", body: `${entry.cwd ?? "Unknown folder"}. Resume it with: claude --resume ${entry.id}`, level: "error" });
      }
      this.close();
      run("terminal.open", { argv: ["claude", "--resume", entry.id], folder: entry.cwd, place: "tab", name: clip(entry.title, 32) });
    });
  }

  copyResumeCommand(cx) {
    const entry = this.rows()[this.at];
    if (!entry) return;
    const command = `cd ${shellQuote(entry.cwd ?? "")} && claude --resume ${entry.id}`;
    cx.write_to_clipboard(command);
    notify({ title: "Copied the resume command", body: command, timeout: 3000 });
  }

  move(step, count) {
    if (count) this.at = (this.at + step + count) % count;
  }

  fit() {
    return this.listH ? Math.max(1, Math.floor(this.listH / ROW)) : 8;
  }

  row(entry, index, t) {
    const live = this.live[entry.id];
    const pr = entry.prs[0];
    const more = entry.prs.length - 1;
    const prFinished = pr?.state === "merged" || pr?.state === "closed";
    const gone = entry.folderGone && !live;
    const showBranch = entry.branchExists && !DEFAULT_BRANCHES.includes(entry.branch);
    const detail = [entry.project, showBranch ? entry.branch : null, gone ? "folder gone" : null].filter(Boolean).join(" · ");
    return h_flex().id(`cp-${entry.id}`).h(ROW).flex_none().px(10).gap(10).items_center().rounded(7).cursor_pointer()
      .when(index === this.at, (el) => el.bg(t.selected ?? t.hover))
      .hover((el) => el.bg(t.hover))
      .on_click((_e, cx) => {
        if (this.at === index) return this.submit("open", cx);
        this.at = index;
        cx.notify();
      })
      .child(v_flex().flex_1().min_w(0).gap(3)
        .child(div().truncate().text_color(gone ? t.muted : t.foreground).when(Boolean(live), (el) => el.font_semibold()).child(entry.title))
        .child(h_flex().min_w(0).gap(8).text_size(12)
          .child(div().flex_none().text_color(t.dim).child(detail))
          .when(Boolean(pr), (el) => el.child(div().flex_1().min_w(0).truncate()
            .text_color(pr.own && !gone && !prFinished ? t.accent : t.muted)
            .child(`#${pr.number}${prFinished ? ` (${pr.state})` : ""}${pr.title ? ` ${pr.title}` : ""}${more > 0 ? `  +${more}` : ""}`)))))
      .child(h_flex().flex_none().gap(6).items_center()
        .when(Boolean(live), (el) => el.child(div().size(7).rounded(4).bg(t[live?.status] ?? t.working)))
        .child(div().text_size(12).text_color(live ? t.foreground : t.muted).child(live ? "live" : ago(entry.mtime))));
  }

  render() {
    const t = theme();
    const rows = this.rows();
    this.at = Math.min(this.at, Math.max(0, rows.length - 1));
    const fit = this.fit();
    const first = Math.max(0, Math.min(this.at - Math.floor(fit / 2), rows.length - fit));
    const status = this.error ?? (this.entries === null ? "Reading sessions…" : rows.length ? null : "No session matches");
    const liveCount = Object.keys(this.live).length;
    return v_flex().id("command-panel").w_full().h(HEIGHT).min_h(0).p(14).gap(10).bg(t.popover).text_size(13)
      .on_key_down((e, cx) => {
        const m = e.modifiers;
        if (e.key === "escape") return this.close();
        const range = this.input.selected_range();
        const nothingSelected = range.start === range.end;
        // With text selected in the search box, Cmd-C copies that text as usual.
        if (m.platform && e.key === "c" && nothingSelected) this.copyResumeCommand(cx);
        else if (e.key === "down" || (m.control && (e.key === "n" || e.key === "j"))) this.move(1, rows.length);
        else if (e.key === "up" || (m.control && (e.key === "p" || e.key === "k"))) this.move(-1, rows.length);
        else return;
        cx.stop_propagation();
        cx.notify();
      })
      .child(h_flex().justify_between().items_center()
        .child(h_flex().gap(8).items_center()
          .child(div().text_size(15).font_semibold().text_color(t.foreground).child("Sessions"))
          .when(liveCount > 0, (el) => el.child(div().text_size(12).text_color(t.dim).child(`${liveCount} live`))))
        .child(div().text_size(12).text_color(t.muted).child(this.entries ? `${rows.length} of ${this.entries.length}` : "")))
      .child(h_flex().h(36).flex_none().px(10).gap(8).items_center().rounded(9).border_1().border_color(t.accent).bg(t.background)
        .child(svg("mods/workspace-chrome/search.svg").size(15).flex_none().text_color(t.dim))
        .child(Input.new(this.input).flex_1().h_full().text_size(12.8).text_color(t.foreground)))
      .child(v_flex().id("cp-list").flex_1().min_h(0).overflow_hidden()
        .on_size_change((size, cx) => {
          const h = size.height / (Number(settings()?.zoom) || 1);
          if (h !== this.listH) { this.listH = h; cx.notify(); }
        })
        .on_scroll_wheel((e, cx) => {
          this.wheel = (this.wheel ?? 0) + (e.delta_lines ? e.delta_lines.y : e.delta.y / ROW);
          const steps = Math.trunc(this.wheel);
          if (steps) { this.wheel -= steps; this.move(-steps, rows.length); cx.notify(); }
        })
        .when(Boolean(status), (el) => el.child(div().p(8).text_color(this.error ? t.blocked : t.muted).child(status ?? "")))
        .children(rows.slice(first, first + fit).map((entry, i) => this.row(entry, first + i, t))))
      .child(div().flex_none().text_size(12).text_color(t.dim).child("Enter go to or resume · ⌘Enter open PR · ⌘C copy resume command · Esc close"));
  }
}
