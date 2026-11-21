// Server-side data for the control dashboard: the board (GitHub issue) and which
// sessions are running on this machine. Read-only except post().
import { execFile } from "node:child_process";
import { readdir, readFile, readlink } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const ISSUE = process.env.BOARD_ISSUE ?? "2";
const COMMENTS = `repos/{owner}/{repo}/issues/${ISSUE}/comments`; // gh fills owner/repo from the git remote
export const HANDLES = ["lead", "frontend", "backend", "brain", "context", "voice", "experts", "web"] as const;

export type Post = { id: number; at: string; body: string; handle: string; tags: string[] };
export type Agent = { handle: string; started: boolean; running: boolean };

let rootDir: string | undefined;
async function root() {
  // The main checkout, even when this runs from a worktree.
  rootDir ??= path.dirname((await run("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"])).stdout.trim());
  return rootDir;
}

async function sh(cmd: string, args: string[], cwd?: string) {
  return (await run(cmd, args, { cwd: cwd ?? (await root()), maxBuffer: 16 << 20 })).stdout;
}

export async function board(n = 80): Promise<Post[]> {
  const count = Number(await sh("gh", ["api", `repos/{owner}/{repo}/issues/${ISSUE}`, "--jq", ".comments"]));
  const last = Math.max(1, Math.ceil(count / 100));
  const pages = last > 1 ? [last - 1, last] : [last];
  const rows: { id: number; at: string; body: string }[] = (
    await Promise.all(pages.map((p) =>
      sh("gh", ["api", `${COMMENTS}?per_page=100&page=${p}`, "--jq", "[.[] | {id, at: .created_at, body}]"])))
  ).flatMap((s) => JSON.parse(s));
  return rows.slice(-n).map((r) => ({
    ...r,
    handle: r.body.match(/^\[([A-Za-z0-9-]+)\]/)?.[1] ?? "sid", // posts typed on GitHub directly are Sid's
    tags: [...new Set([...r.body.matchAll(/(?<![\w-])#([A-Za-z][\w-]*)/g)].map((m) => m[1].toLowerCase()))],
  }));
}

export async function post(text: string) {
  const body = text.startsWith("[sid]") ? text : `[sid] ${text}`;
  await sh("gh", ["api", "-X", "POST", COMMENTS, "-f", `body=${body}`, "--jq", ".id"]);
}

async function claudeCwds() {
  const cwds: string[] = [];
  for (const pid of await readdir("/proc")) {
    if (!/^\d+$/.test(pid)) continue;
    try {
      if ((await readFile(`/proc/${pid}/comm`, "utf8")).trim() === "claude") cwds.push(await readlink(`/proc/${pid}/cwd`));
    } catch { /* process exited or not ours */ }
  }
  return cwds;
}

export async function agents(): Promise<Agent[]> {
  const trees = new Map<string, string>();
  for (const block of (await sh("git", ["worktree", "list", "--porcelain"])).trim().split("\n\n")) {
    const p = block.match(/^worktree (.+)$/m)?.[1];
    const b = block.match(/^branch refs\/heads\/(.+)$/m)?.[1];
    if (p && b) trees.set(b === "main" ? "lead" : b, p);
  }
  const cwds = await claudeCwds();
  return HANDLES.map((handle) => {
    const p = trees.get(handle);
    return { handle, started: !!p, running: !!p && cwds.some((c) => c === p || c.startsWith(p + "/")) };
  });
}
