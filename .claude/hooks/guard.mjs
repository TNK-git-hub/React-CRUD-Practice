#!/usr/bin/env node
// PreToolUse hook: write permissions per agent (agent_type in the hook input).
//   main session (no agent_type) -> orchestrates: does not edit src/ or test/
//   code-writer  -> edits only backend/src, frontend/src, frontend/public
//   test-writer  -> edits only <package>/test/public, frontend/test/e2e
//   spec-writer, planner -> edit only specs/changes/, .specify/feature.json (spec harness)
//   spec-writer additionally: append rows to specs/_system/{traceability,glossary,domain-model}.md
//   private-test-writer -> uses only Read/Grep/Glob/Write; reads only specs/; only creates .ts/.tsx files in
//                          <package>/test/private; does not read src/, test/public/; no Bash (paths checked after symlinks too)
//   other agents -> write nothing
// Bash: subagents (every agent_type) never write files with Bash, only with Edit/Write (the per-agent rules above). Narrow
//   per-agent exceptions: commands the agent's skill tells it to run (BASH_WRITE_EXCEPTIONS), test-writer deletes exactly one test file,
//   code-writer rm / git mv / git restore -- exact files in the src area. Subagents do not run the spec-archive script.
//   Main session: a Bash write into specs/ -> ask the user.
//   Paths in a Bash command are checked as written and resolved (./x, an absolute path, $PWD/x, x after cd …: cmdPaths).
// approval.json and .approved/ (an approval locked by hash): nobody writes them, the main session included; nobody runs
//   `approval.py approve` through Claude (only the user, in their own terminal); anybody may run `approval.py verify`.
//   `private_tests.py` (stale hidden tests): nobody runs it through Claude, the main session included.
// Nobody may read <package>/test/private and .env (private-test-writer included: settings.json also denies Read).
// Nobody (the main session included) reads the hidden-test logs of dispatch.sh (${XDG_STATE_HOME:-~/.local/state}/
//   ai-native-harness/hidden-test-logs/: the hidden tests' output and worktree): no Read / Grep / Glob whose path,
//   pattern or glob names that folder, resolves into it or into a parent of it, no Bash command that names it.
//   Commit and PR text must not name it either (the Bash check sees the whole command line, -m / --body included):
//   write the message to a file with Write and use `git commit -F <file>` (`gh pr create --body-file <file>`).
// Except private-test-writer, nobody may write <package>/test/private.
// Nobody (the main session included) runs test:private / typecheck:private / tsconfig.private through Claude (the output shows the tests);
// test / typecheck commands only follow a strict allow-list (STRICT_TEST below).
// Harness files (.claude/, CLAUDE.md, test config, package.json) -> ask the user.
// exit 2 = block, stderr is sent back to the agent.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const block = (msg) => {
  process.stderr.write(`[guard] ${msg}\n`);
  process.exit(2);
};
const ask = (reason) => {
  process.stdout.write(
    JSON.stringify({
      hookSpecificOutput: {
        hookEventName: "PreToolUse",
        permissionDecision: "ask",
        permissionDecisionReason: `[guard] ${reason}`,
      },
    }),
  );
  process.exit(0);
};
const allow = () => process.exit(0);

let raw = "";
for await (const chunk of process.stdin) raw += chunk;
const { tool_name: tool, tool_input: input = {}, cwd = process.cwd(), agent_type } = JSON.parse(raw || "{}");
const root = process.env.CLAUDE_PROJECT_DIR || cwd;
const agent = agent_type || "main";
const who = agent === "main" ? "Main session" : agent;

// Case-insensitive file system (the default on macOS, Windows): "backend/test/Private" is the same folder as
// "backend/test/private", and `PNPM` runs pnpm. Then every match on paths and Bash commands is done in lower case (fold).
// Probed for real on the project root (APFS can be formatted case-sensitive); if it cannot be probed, guess by platform as allow_paths.py does.
// GUARD_CASE_INSENSITIVE=1 can only FORCE fold ON (so Linux CI checks this branch), never off.
// Every regex matched against a path or command must be written in lower case, or carry the i flag if it must hold capitals (e.g. CLAUDE.md).
const CASE_INSENSITIVE_FS =
  process.env.GUARD_CASE_INSENSITIVE === "1" ||
  (() => {
    const flipped = root.replace(/[a-z]/gi, (c) => (c === c.toLowerCase() ? c.toUpperCase() : c.toLowerCase()));
    if (flipped === root) return process.platform === "darwin" || process.platform === "win32";
    try {
      const a = fs.statSync(root);
      const b = fs.statSync(flipped);
      return a.dev === b.dev && a.ino === b.ino;
    } catch {
      return false; // the case-flipped name does not exist -> case-sensitive
    }
  })();
const fold = (s) => (CASE_INSENSITIVE_FS ? s.toLowerCase() : s);

// Path relative to the project root, e.g. "backend/test/private/a.test.ts". relRaw: case kept; rel: folded.
const relRaw = (p) => path.relative(root, path.resolve(cwd, p)).split(path.sep).join("/");
const rel = (p) => fold(relRaw(p));

// ---- Agent areas: .claude/harness.json (the one source of truth; .specify/scripts/harness_config.py reads the same
// file with the same checks). Schema version 2 only: areas + the stack profile ("stack"; the guard uses its testFile).
// A version 1 file, a missing stack or an invalid one counts as invalid. Missing or invalid -> FAIL-CLOSED: every Edit / Write / MultiEdit / NotebookEdit and every
// Bash write is blocked below. Read / Grep / Glob keep the hard test/private rule (PRIVATE), which does not depend on it.
const HARNESS_CONFIG = ".claude/harness.json";
const AREA_KEYS = ["src", "testPublic", "testE2e", "testPrivate"];
// The stack profile (harness.json "stack", a copy of .claude/stacks/<name>.json): the rules of check_stack in
// harness_config.py. reqFromFileName uses Python's (?P<name>…) syntax, which JS cannot compile: only its form is checked
// here (harness_config.py compiles it).
const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
const sameKeys = (o, keys) => isObj(o) && Object.keys(o).sort().join() === [...keys].sort().join();
const STACK_KEYS = ["name", "runner", "appMarker", "testFile", "scenarioTestCall", "reqFromFileName", "commands"];
const COMMAND_KEYS = ["install", "test", "gate", "lintFile", "runFiles", "private", "privateTypecheck"];
const PLACEHOLDERS = { install: [], test: [], gate: [], lintFile: ["file"], runFiles: ["files", "report"],
  private: ["dir", "report"], privateTypecheck: [] };
const SHELLS = new Set(["sh", "bash", "zsh", "dash", "ksh", "mksh", "fish", "csh", "tcsh", "busybox", "env", "eval", "exec",
  "xargs", "nohup", "sudo", "doas", "time", "nice", "cmd", "powershell", "pwsh"]);
const INLINE_CODE = new Set(["-c", "-e", "--eval", "--command", "-p", "--print"]);
const checkRegex = (where, v) => {
  if (typeof v !== "string" || !v) throw new Error(`${where} must be a regex string`);
  new RegExp(v); // throws on a bad regex
};
const checkText = (where, v) => {
  if (typeof v !== "string" || !v || /[\n\r\0]/.test(v)) throw new Error(`${where} must be a non-empty string without a newline`);
};
const checkArgv = (where, argv, command) => {
  if (!Array.isArray(argv) || !argv.length) throw new Error(`${where} must be a non-empty argv array, not a shell string`);
  argv.forEach((a, i) => checkText(`${where}[${i}]`, a));
  if (!/^[A-Za-z0-9._+/-]+$/.test(argv[0]) || SHELLS.has(argv[0].split("/").pop())) {
    throw new Error(`${where}: argv[0] '${argv[0]}' must be a program, not a shell or a wrapper`);
  }
  for (const a of argv.slice(1)) {
    if (!a.startsWith("-")) break;
    if (INLINE_CODE.has(a)) throw new Error(`${where}: option '${a}' runs inline code`);
  }
  const allowed = PLACEHOLDERS[command];
  const seen = {};
  for (const a of argv) {
    for (const m of a.matchAll(/\{([^{}]*)\}/g)) {
      if (!allowed.includes(m[1])) throw new Error(`${where}: unknown placeholder {${m[1]}}`);
      if (m[1] === "files" && a !== "{files}") throw new Error(`${where}: {files} must be a whole element`);
      seen[m[1]] = (seen[m[1]] || 0) + 1;
    }
  }
  for (const p of allowed) if (!seen[p]) throw new Error(`${where} must hold the placeholder {${p}}`);
  if ((seen.files || 0) > 1) throw new Error(`${where}: {files} may appear only once`);
};
// stack.testFile as the guard joins it into another regex: without a trailing end anchor "$" (an unescaped one: an
// escaped "\$" is a literal dollar and stays), so that \s*$ can follow, and as a non-capturing group, so that a
// top-level "|" in it cannot escape the pattern around it (\.test\.ts$|\.spec\.ts$ would otherwise match any command
// ending in .spec.ts)
const testFileGroup = (re) => `(?:${/(^|[^\\])(\\\\)*\$$/.test(re) ? re.slice(0, -1) : re})`;
const checkStack = (s, packages) => {
  if (!sameKeys(s, STACK_KEYS)) throw new Error(`stack must have exactly the keys ${STACK_KEYS.join(", ")}`);
  if (typeof s.name !== "string" || !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(s.name)) throw new Error("stack.name must be a kebab-case name");
  if (!["vitest", "pytest"].includes(s.runner)) throw new Error("stack.runner must be vitest or pytest");
  if (typeof s.appMarker !== "string" || !/^[A-Za-z0-9._-]+(\/[A-Za-z0-9._-]+)*$/.test(s.appMarker) ||
      s.appMarker.split("/").some((x) => x === "." || x === "..")) throw new Error("stack.appMarker must be a relative path");
  checkRegex("stack.testFile", s.testFile);
  new RegExp(`x${testFileGroup(s.testFile)}\\s*$`); // the joined form compiles too (else invalid: fail-closed, not a crash)
  checkRegex("stack.scenarioTestCall", s.scenarioTestCall);
  if (typeof s.reqFromFileName !== "string" || !s.reqFromFileName.includes("(?P<req>")) {
    throw new Error("stack.reqFromFileName must be a regex string with the group (?P<req>...)");
  }
  const c = s.commands;
  if (!sameKeys(c, COMMAND_KEYS)) throw new Error(`stack.commands must have exactly the keys ${COMMAND_KEYS.join(", ")}`);
  if (c.install !== null) checkArgv("stack.commands.install", c.install, "install");
  checkArgv("stack.commands.test", c.test, "test");
  if (!Array.isArray(c.gate) || !c.gate.length) throw new Error("stack.commands.gate must be a non-empty list");
  c.gate.forEach((g, i) => {
    if (!sameKeys(g, ["label", "argv"])) throw new Error(`stack.commands.gate[${i}] must have exactly the keys label, argv`);
    checkText(`stack.commands.gate[${i}].label`, g.label);
    checkArgv(`stack.commands.gate[${i}].argv`, g.argv, "gate");
  });
  if (c.lintFile !== null) {
    if (!sameKeys(c.lintFile, ["package", "match", "argv"])) throw new Error("stack.commands.lintFile must have exactly the keys package, match, argv");
    if (!packages.includes(c.lintFile.package)) throw new Error("stack.commands.lintFile.package is not one of the packages");
    checkRegex("stack.commands.lintFile.match", c.lintFile.match);
    checkArgv("stack.commands.lintFile.argv", c.lintFile.argv, "lintFile");
  }
  checkArgv("stack.commands.runFiles", c.runFiles, "runFiles");
  checkArgv("stack.commands.private", c.private, "private");
  if (c.privateTypecheck !== null) {
    if (!sameKeys(c.privateTypecheck, ["argv", "errorPattern"])) throw new Error("stack.commands.privateTypecheck must have exactly the keys argv, errorPattern");
    checkArgv("stack.commands.privateTypecheck.argv", c.privateTypecheck.argv, "privateTypecheck");
    checkRegex("stack.commands.privateTypecheck.errorPattern", c.privateTypecheck.errorPattern);
  }
};
const checkConfig = (c) => {
  const isList = (v) => Array.isArray(v) && v.every((x) => typeof x === "string");
  if (!c || typeof c !== "object" || Array.isArray(c)) throw new Error("must be a JSON object");
  const extra = Object.keys(c).filter((k) => !["version", "packages", "areas", "stack"].includes(k));
  if (extra.length) throw new Error(`unknown key(s) ${extra.join(", ")}`);
  if (c.version !== 2) throw new Error("version must be 2 (schema with the stack profile, see .claude/stacks/)");
  if (!isList(c.packages) || !c.packages.length || !c.packages.every((p) => /^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(p)) ||
      new Set(c.packages).size !== c.packages.length) throw new Error("packages must be a non-empty list of names");
  const a = c.areas;
  if (!a || typeof a !== "object" || Object.keys(a).sort().join() !== [...AREA_KEYS].sort().join()) {
    throw new Error(`areas must have exactly the keys ${AREA_KEYS.join(", ")}`);
  }
  for (const k of AREA_KEYS) {
    if (!isList(a[k])) throw new Error(`areas.${k} must be a list of paths`);
    if ((k === "src" || k === "testPublic") && !a[k].length) throw new Error(`areas.${k} must not be empty`);
    for (const v of a[k]) {
      if (!/^[A-Za-z0-9._-]+(\/[A-Za-z0-9._-]+)*$/.test(v) || v.split("/").some((s) => s === "." || s === "..")) {
        throw new Error(`areas.${k}: '${v}' must be a relative path without '.', '..' or a trailing '/'`);
      }
      if ((k === "testPublic" || k === "testPrivate") && !c.packages.includes(v.split("/")[0])) {
        throw new Error(`areas.${k}: '${v}' is not inside one of the packages`);
      }
    }
  }
  if (!("stack" in c)) throw new Error("stack is missing (a copy of a profile of .claude/stacks/)");
  checkStack(c.stack, c.packages);
};
let CFG = null;
let CONFIG_ERR = "";
try {
  CFG = JSON.parse(fs.readFileSync(path.join(root, HARNESS_CONFIG), "utf8"));
  checkConfig(CFG);
} catch (e) {
  CFG = null;
  CONFIG_ERR = e && e.code === "ENOENT" ? "file not found" : String((e && e.message) || e);
}
const CONFIG_MSG = `${HARNESS_CONFIG} missing or invalid (${CONFIG_ERR}): every file write is blocked until it is fixed (by hand, outside Claude).`;
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
const alt = (list) => (list.length ? list.map(reEsc).join("|") : "(?!)"); // empty list -> matches nothing
const areasOf = (...keys) => (CFG ? [...new Set(keys.flatMap((k) => CFG.areas[k]))] : []);
const PACKAGES = CFG ? CFG.packages : [];
const SRC_AREAS = areasOf("src");
const TEST_WRITABLE_AREAS = areasOf("testPublic", "testE2e"); // interactive.testWritable
const PRIVATE_AREAS = areasOf("testPrivate");
// testPublic inside its package ("test/public"): the path arguments a test command may take
const PKG_TEST_DIRS = [...new Set(areasOf("testPublic").map((a) => a.slice(a.indexOf("/") + 1)))];
const TEST_FILE = CFG ? testFileGroup(CFG.stack.testFile) : "(?!)"; // (?:testFile without its "$"), to append \s*$
// Paths and commands are compared folded (see fold above): the regexes are built from folded areas too
const ENV = /(^|\/)\.env(\.[\w-]+)?$/;
// Approvals locked by hash (.specify/scripts/approval.py): approval.json and its copies in .approved/ are written only by approval.py,
// when the user runs approve in their own terminal. No agent (the main session included) writes them or runs approve.
const APPROVAL = /(^|\/)(approval\.json$|\.approved(\/|$))/;
const APPROVAL_REF = /(^|[\s/'"=<>])(approval\.json|\.approved)(?=$|[\s/'"<>;&|)`])/;
const PRIVATE = /(^|\/)test\/private(\/|$)/;
const TEST_ANY = /(^|\/)test(\/|$)/;
const TEST_WRITABLE = new RegExp(`^(${alt(TEST_WRITABLE_AREAS.map(fold))})(\\/|$)`);
const SRC = new RegExp(`^(${alt(SRC_AREAS.map(fold))})(\\/|$)`);
const SPEC_WRITABLE = /^(specs\/changes\/|\.specify\/feature\.json$)/;
// spec-writer (/speckit-specify) may also append rows to these three files; the allow_paths.py rule in its frontmatter allows exactly the same three.
const SPEC_SYSTEM_APPEND = /^specs\/_system\/(traceability|glossary|domain-model)\.md$/;
// k8s/agents/tasks/ is not harness: the main session writes task files there (skill dispatch-agents)
// i flag: it holds CLAUDE.md (capitals) and must still match after fold
const HARNESS = /^(\.claude\/|\.github\/|ci\/|harness\/|k8s\/(?!agents\/tasks\/)|CLAUDE\.md$|pnpm-lock\.yaml$|pnpm-workspace\.yaml$)|(^|\/)(package\.json|(vitest|stryker)\.config\.[cm]?[jt]s)$/i;

// ---------- private-test-writer: writes hidden tests from the spec only ----------
const PTW = "private-test-writer";
const PTW_TOOLS = ["Read", "Grep", "Glob", "Write"];
const PTW_READABLE = /^specs(\/|$)/;
// compared on the unfolded path (exact lowercase on disk, see ptwPathOk): built from the areas as written
const PTW_WRITABLE = new RegExp(`^(${alt(PRIVATE_AREAS)})\\/[\\w./-]+\\.tsx?$`);

// Like rel() but following symlinks: realpath of the nearest existing ancestor + the part that does not exist yet (a file about to be created).
// Broken symlink (realpath fails) -> null, the caller blocks.
const lexists = (q) => {
  try {
    fs.lstatSync(q);
    return true;
  } catch {
    return false;
  }
};
const realRelWith = (p, realpath) => {
  try {
    let cur = path.resolve(cwd, p);
    const rest = [];
    while (!lexists(cur) && path.dirname(cur) !== cur) {
      rest.unshift(path.basename(cur));
      cur = path.dirname(cur);
    }
    const real = path.join(realpath(cur), ...rest);
    return path.relative(realpath(root), real).split(path.sep).join("/");
  } catch {
    return null;
  }
};
const realRel = (p) => {
  const r = realRelWith(p, fs.realpathSync);
  return r === null ? null : fold(r);
};

// ---------- Hidden-test logs: k8s/agents/dispatch.sh (run_private) writes the hidden tests' output and their worktree to
// ${XDG_STATE_HOME:-$HOME/.local/state}/ai-native-harness/hidden-test-logs/, outside the repo. They are for the user only.
// Matched on the folder's name (any form: absolute, ~, $HOME, ${XDG_STATE_HOME…}; quotes and backslashes dropped first, so
// hidden-test-"logs" does not slip through; always case-insensitive) and, for Read / Grep / Glob, on the path after
// resolving symlinks (hiddenLogsSearch). A Bash command that builds the name at run time (a variable, a glob, a string
// put together by a script) is not caught: a reminder, not a lock.
// The base folder as dispatch.sh computes it: XDG_STATE_HOME only when absolute (XDG Base Directory spec: a relative one
// is ignored), otherwise ~/.local/state.
const XDG_STATE = process.env.XDG_STATE_HOME || "";
const HIDDEN_LOGS_DIR = path.join(path.isAbsolute(XDG_STATE) ? XDG_STATE : path.join(os.homedir(), ".local", "state"),
  "ai-native-harness", "hidden-test-logs");
const HIDDEN_LOGS_MSG = `The hidden-test logs (${HIDDEN_LOGS_DIR}/) are for the user only: they hold the output of the hidden tests. Nobody reads them through Claude, the main session included. Report dispatch.sh's PRIVATE line to the user; the user opens the log in their own terminal.`;
const namesHiddenLogs = (s) => /hidden-test-logs/i.test(String(s || "").replace(/["'\\]/g, ""));
// ~, ~/…, $HOME, ${HOME} at the start -> the home folder (the tools get the path as written)
const expandHome = (p) => String(p || "").replace(/^(~|\$HOME|\$\{HOME\})(?=\/|$)/, () => os.homedir());
// Absolute path after symlinks, one segment at a time as the file system walks it: each existing segment is replaced by
// its realpath BEFORE a later ".." is applied ("link/.." is the parent of the link's target, not the folder that holds
// the link). A segment that does not exist, or a broken symlink: kept as written (its name is still checked). Lower
// case: the check always ignores case.
const realAbs = (p, base = cwd) => {
  const s = expandHome(p);
  let cur = path.parse(cwd).root;
  for (const seg of (path.isAbsolute(s) ? s : `${base}${path.sep}${s}`).split(/[\\/]+/)) {
    if (!seg || seg === ".") continue;
    if (seg === "..") {
      cur = path.dirname(cur);
      continue;
    }
    const next = path.join(cur, seg);
    try {
      cur = lexists(next) ? fs.realpathSync.native(next) : next;
    } catch {
      cur = next;
    }
  }
  return cur.toLowerCase();
};
const within = (dir, p) => {
  const r = path.relative(dir, p);
  return r === "" || (r !== ".." && !r.startsWith(`..${path.sep}`) && !path.isAbsolute(r));
};
const HIDDEN_LOGS_REAL = realAbs(HIDDEN_LOGS_DIR);
// a resolved path that is the folder, inside it, a parent of it (a search there walks into it), or names it
const touchesHiddenLogs = (real) => within(HIDDEN_LOGS_REAL, real) || within(real, HIDDEN_LOGS_REAL) || namesHiddenLogs(real);
// The folder a glob starts from: its literal prefix (before the first * ? [ {) cut back to the last "/". No wildcard:
// the glob is a path. "a/b*" -> "a", "*.ts" -> "" (the base itself), "/x*" -> "/".
const globDir = (g) => {
  const s = String(g || "");
  const i = s.search(/[*?[{]/);
  if (i < 0) return s;
  const j = s.slice(0, i).lastIndexOf("/");
  return j < 0 ? "" : s.slice(0, j) || "/";
};
// Read / Grep / Glob: true when the call names the folder, or its target (Read: the file; Grep / Glob: the search root,
// the working folder when no path is given) or the folder a glob starts from resolves into it, or (Grep / Glob) to a
// parent of it (~/.local/state, ~/.local, ~, /). Grep's pattern is a regular expression, never a path: name check only.
const hiddenLogsSearch = (tool, input) => {
  const target = String(input.file_path || input.path || "");
  if ([target, input.pattern, input.glob].some(namesHiddenLogs)) return true;
  const root = realAbs(target);
  if (tool === "Read") return within(HIDDEN_LOGS_REAL, root) || namesHiddenLogs(root);
  if (touchesHiddenLogs(root)) return true;
  const globs = [tool === "Glob" ? input.pattern : "", input.glob].filter((g) => g);
  return globs.some((g) => touchesHiddenLogs(realAbs(globDir(g), path.resolve(cwd, expandHome(target)))));
};
// Glob pattern / Grep glob with a ".." segment (between / { , } or at an end): the glob climbs out of the folder it
// starts from. Blocked when that folder (globDir, from the search root) is "" (a wildcard or brace comes before the "..",
// so how far it climbs is not known here) or resolves, after symlinks, outside the project; "src/../src/**" stays
// allowed. Every role: the hidden-test logs and the rest of the home folder are outside the project.
const DOTDOT_SEGMENT = /(^|[\\/{,])\.\.(?=[\\/},]|$)/;
const ROOT_REAL = realAbs(root);
const globEscapes = (tool, input) => {
  const base = path.resolve(cwd, expandHome(String(input.path || "")));
  return [tool === "Glob" ? input.pattern : "", input.glob]
    .map((g) => String(g || ""))
    .some((g) => {
      if (!DOTDOT_SEGMENT.test(g)) return false;
      const d = globDir(g);
      return d === "" || !within(ROOT_REAL, realAbs(d, base));
    });
};
// True both on the literal path and after following symlinks.
// exactCase: matched on the path NOT folded, the existing part taken with its exact case on disk (realpathSync.native):
// PTW may only write exactly "test/private" in lower case, even when "test/Private" already exists on disk (vitest / run_private could miss it).
const ptwPathOk = (p, re, { exactCase = false } = {}) => {
  const lit = exactCase ? relRaw(p) : rel(p);
  const real = exactCase ? realRelWith(p, fs.realpathSync.native) : realRel(p);
  return re.test(lit) && real !== null && re.test(real);
};

if (agent === PTW && !PTW_TOOLS.includes(tool)) {
  block(`${PTW} may only use ${PTW_TOOLS.join(", ")} (no running tests, no Bash).`);
}

// ---------- Edit / Write ----------
if (["Edit", "Write", "MultiEdit", "NotebookEdit"].includes(tool)) {
  if (CONFIG_ERR) block(CONFIG_MSG);
  const target = input.file_path || input.notebook_path || "";
  if (agent === PTW) {
    // PTW_WRITABLE is matched on the path not folded (exact lower case); the other block rules still match the folded path
    if (target && ptwPathOk(target, PTW_WRITABLE, { exactCase: true })) allow();
    block(`${PTW} may only create .ts/.tsx files in ${PRIVATE_AREAS.map((a) => `${a}/`).join(" or ")} (may not write ${target ? rel(target) : "(no file_path)"}).`);
  }
  if (!target) allow();
  const r = rel(target);
  if (r.startsWith("../")) allow(); // outside the project (e.g. scratchpad)

  if (ENV.test(r)) block("Nobody may edit .env files.");
  if (PRIVATE.test(r)) block("Nobody may edit test/private.");
  if (APPROVAL.test(r)) block(`${who} may not edit ${r}: only the user writes it, with approval.py approve in their own terminal.`);
  if (TEST_ANY.test(r)) {
    if (agent === "test-writer" && TEST_WRITABLE.test(r)) allow();
    block(`${who} may not edit ${r}. Only test-writer may write to ${TEST_WRITABLE_AREAS.join(", ")}.`);
  }
  if (SRC.test(r)) {
    if (agent === "code-writer") allow();
    block(`${who} may not edit ${r}. Only code-writer may edit production code.`);
  }
  if (HARNESS.test(r)) {
    // harness/ (the model table) is the main session's only: code-writer has no reason to ask for it
    if (agent === "main" || (agent === "code-writer" && !/^harness\//i.test(r))) ask(`${who} wants to edit the harness file ${r}.`);
    block(`${who} may not edit the harness file ${r}.`);
  }
  // Spec harness: spec-writer / planner only write the spec of the change in progress.
  // The allow_paths.py hook in their frontmatter narrows it further (e.g. the planner may only Edit a few sections of spec.md).
  if ((agent === "spec-writer" || agent === "planner") && SPEC_WRITABLE.test(r)) allow();
  if (agent === "spec-writer" && SPEC_SYSTEM_APPEND.test(r)) allow();
  if (agent === "main") allow();
  block(`${who} may not edit ${r} (outside this agent's area).`);
}

// ---------- Read / Grep / Glob ----------
if (["Read", "Grep", "Glob"].includes(tool)) {
  const target = input.file_path || input.path || "";
  // hidden-test logs: every role, the main session and private-test-writer included
  if (hiddenLogsSearch(tool, input)) block(HIDDEN_LOGS_MSG);
  if (globEscapes(tool, input)) {
    block(`A glob with ".." may only climb inside the project: start it from a folder inside the project (e.g. "src/**"), not "" or a folder outside.`);
  }
  if (agent === PTW) {
    // allow-list: only specs/ => src/, test/public/, test/private/ and every other place are blocked
    if (!target) block(`${PTW} must pass a path inside specs/ (e.g. "specs/changes/NNN-<name>").`);
    if (!ptwPathOk(target, PTW_READABLE)) block(`${PTW} may only read specs/ (may not read ${rel(target)}).`);
    // a glob must not escape the path checked above
    const globs = [tool === "Glob" ? input.pattern : "", input.glob].map((g) => String(g || ""));
    if (globs.some((g) => g.includes("..") || path.isAbsolute(g) || g.startsWith("~"))) {
      block(`${PTW}: a glob may not contain "..", an absolute path or "~".`);
    }
  }
  if (target && PRIVATE.test(rel(target))) block("Reading test/private is not allowed.");
  if (PRIVATE.test(fold(String(input.pattern || ""))) || PRIVATE.test(fold(String(input.glob || "")))) {
    block("Reading test/private is not allowed.");
  }
  allow();
}

// ---------- Bash ----------
// The guard only reads the command string, never the content of a script file the command runs. The rules on inline
// code (python3 - <<EOF, node -e, bash -c …) are reminders, not a lock: the real locks are approval.py's TTY check,
// the hashes CI checks (spec_check / approval.json) and the gates of k8s/agents/run.sh.
if (tool === "Bash") {
  // fold: `cat …/Private/…` and `PNPM test a` do not slip past the lower-case regexes below
  const rawCmd = String(input.command || "");
  const cmd = fold(rawCmd);
  // hidden-test logs: matched on the raw command (pcmd below drops paths outside the project), every role
  if (namesHiddenLogs(rawCmd)) block(HIDDEN_LOGS_MSG);

  // ---- Text for the PATH rules (test/, test/private, src/, harness, approval.json / .approved/, specs/) ----
  // 1. Heredoc bodies fed to a command that does not run code (cat, tee, git commit -F -, …) are data: dropped.
  //    Bodies fed to an interpreter / shell (directly, through env / npx / pnpm exec, or piped on the same line),
  //    or to xargs / source / eval / a shell loop / patch / git apply|am, are code or file operations: kept.
  // 2. A token that is an absolute path (or starts with ~, or $VAR/ for a VAR set on this line to an absolute path or
  //    to `mktemp -d [abs template]`) is resolved: realpath of its nearest existing ancestor + the rest. Outside the
  //    project (resolved root) -> dropped; inside (also through a symlink from /tmp) -> replaced by that real path.
  //    Relative tokens and unknown variables stay as they are (checked as before).
  const CODE_CONSUMER = /^(node|python[\d.]*|perl|ruby|bash|sh|zsh|dash|deno|bun|tsx|ts-node|eval|source|\.|xargs|while|until|for|do|done|then|else|patch)$/;
  const runsCode = (seg) => {
    let w = seg.trim().replace(/^((\w+=\S*|time|command|exec|nice|nohup|sudo|env)\s+)+/, "").split(/\s+/).filter(Boolean);
    for (let hop = 0; hop < 3 && w.length; hop++) {
      const p = path.basename(w[0]).toLowerCase();
      if (CODE_CONSUMER.test(p)) return true;
      if (p === "git" && w.some((a) => /^(apply|am)$/i.test(a))) return true;
      if (/^(npx|pnpx|bunx)$/.test(p)) {
        const j = w.slice(1).findIndex((a) => !a.startsWith("-"));
        w = j >= 0 ? w.slice(j + 1) : [];
        continue;
      }
      if (/^(pnpm|npm|yarn)$/.test(p)) {
        const j = w.findIndex((a) => a === "exec" || a === "dlx");
        w = j >= 0 ? w.slice(j + 1) : [];
        continue;
      }
      return false;
    }
    return false;
  };
  const stripHeredocs = (text, dropAll) => {
    const START = /(?<!<)<<(-?)\s*(['"]?)(\w+)\2/g;
    let out = "", from = 0, m;
    while ((m = START.exec(text))) {
      const lineEnd = text.indexOf("\n", m.index);
      if (lineEnd === -1) break; // no body
      const lineStart = text.lastIndexOf("\n", m.index) + 1;
      const term = new RegExp(String.raw`\n${m[1] ? String.raw`\t*` : ""}${m[3]}(?=\n|$)`, "g");
      term.lastIndex = lineEnd;
      const t = term.exec(text);
      const bodyEnd = t ? t.index : text.length;
      const code = text.slice(lineStart, lineEnd).split(/&&|\|\||\$\(|[;&|()`]/).some(runsCode);
      if (dropAll || !code) {
        out += text.slice(from, lineEnd);
        from = bodyEnd;
      }
      START.lastIndex = t ? t.index + t[0].length : text.length;
    }
    return out + text.slice(from);
  };
  const rootReal = (() => {
    try {
      return fs.realpathSync.native(root);
    } catch {
      return path.resolve(root);
    }
  })();
  const realish = (p) => {
    let cur = path.resolve(p);
    const rest = [];
    while (!lexists(cur) && path.dirname(cur) !== cur) {
      rest.unshift(path.basename(cur));
      cur = path.dirname(cur);
    }
    try {
      return path.join(fs.realpathSync.native(cur), ...rest);
    } catch {
      return null; // broken symlink on the way: keep the token as it is
    }
  };
  const vars = {};
  for (const m of rawCmd.matchAll(/(?:^|[\s;&|(])(\w+)=["']?\$\(\s*mktemp\b([^)]*)\)/g)) {
    const a = m[2].trim().split(/\s+/).filter(Boolean);
    const pi = a.indexOf("-p");
    const tpl = a.filter((x, i) => !x.startsWith("-") && !(pi >= 0 && i === pi + 1)).pop();
    if (pi >= 0 && a[pi + 1] && path.isAbsolute(a[pi + 1])) vars[m[1]] = path.join(a[pi + 1], tpl || "tmp.X");
    else if (tpl && path.isAbsolute(tpl)) vars[m[1]] = tpl;
    else if (!tpl || a.includes("-t")) vars[m[1]] = path.join(os.tmpdir(), tpl || "tmp.X");
    // a relative template is relative to an unknown cwd: no value, the token stays as it is
  }
  for (const m of rawCmd.matchAll(/(?:^|[\s;&|(])(\w+)=(["']?)(\/[^\s'";&|)`$]*)\2(?=[\s;&|)]|$)/g)) vars[m[1]] = m[3];
  const rewritePaths = (text) =>
    text.replace(/(^|[\s'"=<>|;&()`])((?:~|\$\{?\w+\}?)?\/[^\s'"<>|;&()`]*)/g, (all, pre, tok) => {
      let p = tok;
      if (p.startsWith("~")) p = os.homedir() + p.slice(1);
      else if (p.startsWith("$")) {
        const v = /^\$\{?(\w+)\}?/.exec(p);
        if (!v || !(v[1] in vars)) return all; // unknown variable: as before
        p = vars[v[1]] + p.slice(v[0].length);
      }
      const real = realish(p);
      if (real === null) return all;
      const r = path.relative(fold(rootReal), fold(real));
      const inside = r === "" || (!r.startsWith("..") && !path.isAbsolute(r));
      return inside ? pre + real : pre;
    });
  const pathText = (dropAll) => fold(rewritePaths(stripHeredocs(rawCmd, dropAll)));
  const pcmd = pathText(false); // data heredoc bodies and paths outside the project removed
  const pcmdBare = pathText(true); // also code heredoc bodies removed: a rule matching pcmd only came from code
  const fromCode = (re) => re.test(pcmd) && !re.test(pcmdBare);
  const HEREDOC_TEST_MSG = "Code in a heredoc mentions test/ (it may read, run or write tests). Run tests with a command of the allowed form (`pnpm [--filter " + PACKAGES.join("|") + "] test [" + PKG_TEST_DIRS.map((d) => `${d}/…`).join(" | ") + "] [-t=<scenario ID>]`); for anything else, ask the user.";
  const HEREDOC_APPROVAL_MSG = "Code in a heredoc may write approval files. Read the approval state with `python3 .specify/scripts/approval.py verify ...`; for anything else, ask the user.";

  // ---- The same paths, resolved ----
  // The regexes on pcmd below only see a path as it is written. cmdPaths works out where every word of the command points
  // and returns it relative to the project root (folded, no "." / ".."): ./x, a/../x, ../<project>/x, an absolute path,
  // ~/x, $PWD/x, $HOME/x, $CLAUDE_PROJECT_DIR/x, $(pwd)/x, $(git rev-parse --show-toplevel)/x, a VAR of `vars`, >x with no
  // space, quotes inside a name, and x after `cd dir` or `git -C dir`. Words that point outside the project are left out.
  // It is used IN ADDITION to the regexes, so it can only make a rule stricter. Not caught: a name built at run time (a
  // glob, another variable, the code of python -c / node -e), a script file that writes, a whole parent folder (rm -rf .).
  //   every: also bare words with no "/" that no command is known to take as a file (for rules that forbid reading)
  const KNOWN = { ...vars, PWD: cwd, HOME: os.homedir(), CLAUDE_PROJECT_DIR: root };
  const FILE_ARGS = /^(rm|rmdir|mv|cp|tee|touch|mkdir|chmod|truncate|sed)$/;
  const isDir = (d) => {
    try {
      return fs.statSync(d).isDirectory();
    } catch {
      return false;
    }
  };
  const cmdPaths = (dropAll, every) => {
    const text = stripHeredocs(rawCmd, dropAll)
      .replace(/\\\n/g, " ")
      .replace(/>\|/g, ">").replace(/>&(?!\s*[\d-])/g, ">") // >| file, >& file: not a pipe, not a background job
      .replace(/\$\(\s*pwd(\s+-[LP])?\s*\)|`\s*pwd(\s+-[LP])?\s*`/g, "$${PWD}")
      .replace(/\$\(\s*git\s+rev-parse\s+--show-toplevel\s*\)|`\s*git\s+rev-parse\s+--show-toplevel\s*`/g, "$${CLAUDE_PROJECT_DIR}");
    const bare = (s) => s.replace(/["'\\]/g, "");
    const expand = (s) =>
      s.replace(/\$(?:\{(\w+)\}|(\w+))/g, (all, a, b) => (Object.hasOwn(KNOWN, a || b) ? KNOWN[a || b] : all))
        .replace(/^~(?=\/|$)/, () => os.homedir());
    const found = new Set();
    const add = (word, bases) => {
      for (const base of bases) {
        const abs = path.resolve(base, expand(word));
        for (const q of new Set([abs, realish(abs)])) {
          if (q === null) continue;
          for (const top of new Set([path.resolve(root), rootReal])) {
            const r = path.relative(fold(top), fold(q)).split(path.sep).join("/");
            if (r && r !== ".." && !r.startsWith("../") && !path.isAbsolute(r)) found.add(r);
          }
        }
      }
    };
    // Folders the words may be relative to. After `cd dir` only dir, when that is certain: dir exists and the command has
    // no ( ) (a subshell ends) and no | & (a cd there does not last); otherwise the earlier folders stay possible too.
    let bases = [cwd];
    const certain = !/[()`]|(^|[^|])\|([^|]|$)|(^|[^&>])&([^&>]|$)/.test(text);
    for (const piece of text.split(/&&|\|\||[;&|\n()`]/)) {
      const cd = /^\s*(?:(?:\{|!|if|then|else|do|while|until|builtin|command)\s+)*(?:cd|pushd)\s+(?:-[LPe]+\s+|--\s+)*(\S.*?)\s*$/.exec(piece);
      if (cd) {
        const to = bases.map((b) => path.resolve(b, expand(bare(cd[1]))));
        bases = [...new Set(certain && to.every(isDir) ? to : [...bases, ...to])].slice(0, 16);
        if (every) add(".", bases);
        continue;
      }
      const plain = bare(piece);
      const c = /\s-C\s*(\S+)/.exec(plain);
      const from = c ? [...bases, ...bases.map((b) => path.resolve(b, expand(c[1])))] : bases;
      const split = (s) => s.split(/[\s'"=<>,]+/).filter(Boolean);
      const quoted = [...piece.matchAll(/"([^"]*)"|'([^']*)'/g)].map((m) => m[1] ?? m[2]).filter((s) => /\s/.test(s) && /^[~$./]/.test(s));
      for (const w of new Set([...split(piece), ...split(plain), ...quoted])) if (every || /\/|^\./.test(w)) add(w, from);
      // words with no "/": only where a file is expected, so that `npm ci > log` does not name the folder ci/
      for (const m of plain.matchAll(/>+\s*([^\s<>]+)/g)) add(m[1], from);
      const w = plain.trim().replace(/^((\w+=\S*|time|command|exec|nice|nohup|sudo|env|xargs|\{|!|if|then|else|do)\s+)+/, "").split(/\s+/);
      const g = w[0] === "git" ? w.findIndex((a) => /^(rm|mv)$/.test(a)) : -1;
      if (FILE_ARGS.test(path.basename(w[0])) || g > 0) for (const a of w.slice(g > 0 ? g + 1 : 1)) if (!a.startsWith("-")) add(a, from);
    }
    return [...found];
  };

  // Drop heredoc bodies, quoted strings and harmless redirects: a commit message or a quoted string is not blocked by mistake.
  // Used for every check below, except the test/private path check (run on the raw command, so that `cat "…"` does not slip through).
  // stripHeredocs drops only the BODY: the rest of the line that opens it (`| python3`, `> path`) stays visible.
  const ops = stripHeredocs(cmd, true)
    .replace(/'[^']*'|"[^"]*"/g, "''")
    .replace(/\d?>&\d/g, "")
    .replace(/[\d&]?>>?\s*\/dev\/null/g, "");

  // Hidden tests: the output of vitest / tsc prints the test code as is. Nobody runs them through Claude, the main session included;
  // the user runs them in their own terminal. The hook only sees the raw command, so `bash k8s/agents/dispatch.sh …` still runs run_private.
  if (/test:private|typecheck:private|tsconfig\.private/.test(ops)) {
    block("Do not run hidden (private) tests through Claude (the output shows the content of the tests). The user runs `pnpm test:private` / `pnpm typecheck:private` in their own terminal.");
  }
  if (/test\/private/.test(pcmd)) block(fromCode(/test\/private/) ? HEREDOC_TEST_MSG : "Reading or running test/private through Claude is not allowed.");
  const everyPath = cmdPaths(false, true);
  if (everyPath.some((r) => PRIVATE.test(r))) block("Reading or running test/private through Claude is not allowed.");
  // Approval: only the user (even when the string is in quotes or after `script`, `bash -c`). approval.py verify is allowed.
  if (/approval\.py\s+approve\b/.test(cmd)) {
    block("Only the user runs this command, in their own terminal: `python3 .specify/scripts/approval.py approve …`. Agents may only run `approval.py verify`.");
  }
  // Hidden tests made stale by a change (private_tests.py reads, moves and lists them): only the user runs it, every
  // agent and the main session included. Blocked when the command RUNS it: the name as a word of its own (not after a
  // letter, digit, _, . or -; quotes allowed) followed by stale|quarantine|restore. Naming it otherwise (a commit
  // message, git grep, test_private_tests.py, --help) is fine. This rule is only a reminder: the real barrier is the
  // TTY check inside private_tests.py (an agent has no terminal).
  if (/(^|[^a-z0-9_.-])["']?private_tests\.py["']?\s+(stale|quarantine|restore)\b/i.test(cmd)) {
    block("Only the user runs this command, in their own terminal: `python3 .specify/scripts/private_tests.py stale|quarantine|restore --change <change>`.");
  }

  // Test / typecheck commands: a strict allow-list; no match means block (it never falls through to "no write, so allow").
  // vitest filters files by a substring of the path (`pnpm test a` also runs hidden tests with an "a" in them), so an argument may only be
  // a path starting with test/public/ (optionally prefixed with backend/ frontend/) and without ".." (test/public/../private/x)
  // or one of the listed flags (TEST_FLAG), always in the --flag=value form (a value without "/", ".."). Every other flag is
  // blocked: --root / --dir / --config / -r / -c make vitest skip the package config, and with it the script's --exclude.
  // A pnpm/npx/… command segment with a quoted string or "$" must match the pattern too (blocks `pnpm "test:pri"vate`, `pnpm $X`).
  const JS_TOOL = /^(pnpm|pnpx|npx|npm|yarn|bunx?|vitest|tsc)$/;
  const PKG_ALT = alt(PACKAGES.map(fold));
  // [nN], [pP]: the command is folded on a case-insensitive file system (see fold)
  const TEST_FLAG = String.raw`--|(-t|--test[nN]ame[pP]attern)=(?![^\s]*\.\.)[\w.:,@+*-]+|--reporter=(default|verbose)`;
  const ARG = String.raw`(${TEST_FLAG}|(?![^\s]*\.\.)((${PKG_ALT})\/)?(${alt(PKG_TEST_DIRS.map(fold))})\/[\w./-]*)`;
  const STRICT_TEST = new RegExp(
    String.raw`^pnpm(\s+--filter[\s=](${PKG_ALT}))?(\s+run)?\s+(test|typecheck|typecheck:test|ci:local)(\s+${ARG})*$`,
  );
  const segments = ops.split(/&&|\|\||\$\(|[;&|\n()`]/).map((s) => s.trim()).filter(Boolean);
  let testSegments = 0;
  for (const seg of segments) {
    // any word, not only the program: a wrapper with options of its own (env -i, nice -n 5, sudo -u x, time -p, xargs)
    // must not hide `pnpm test --root=…` from the allow-list
    const bases = seg.split(/\s+/).map((w) => path.basename(w));
    const testLike =
      (bases.some((b) => JS_TOOL.test(b)) && (/\b(test|typecheck|vitest|tsc)\b/.test(seg) || /''|\$/.test(seg))) ||
      (bases.includes("node") && /\b(vitest|tsc)\b/.test(seg));
    if (!testLike) continue;
    if (!STRICT_TEST.test(seg)) {
      block(`Test / typecheck command not in the allowed form: \`${seg}\`. Use only \`pnpm [--filter ${PACKAGES.join("|")}] test|typecheck|typecheck:test|ci:local [${PKG_TEST_DIRS.map((d) => `${d}/…`).join(" | ")}] [-t=<scenario ID>] [--reporter=default|verbose]\` (other flags are not allowed).`);
    }
    testSegments++;
  }
  if (segments.length === 1 && testSegments === 1) allow();

  // ---- Commands that write files with Bash ----
  // Like ops, but quotes around strings of safe characters only are removed ("specs/a" -> specs/a, 'rm' -> rm): so command names
  // and paths in quotes can be read. Strings with spaces, > ; | & $ ` still become '' as in ops.
  const opsU = stripHeredocs(cmd, true)
    .replace(/'([\w./:@+=,-]*)'|"([\w./:@+=,-]*)"/g, "$1$2")
    .replace(/'[^']*'|"[^"]*"/g, "''")
    .replace(/\d?>&\d/g, "")
    .replace(/[\d&]?>>?\s*\/dev\/null/g, "");
  const segsU = opsU.split(/&&|\|\||\$\(|[;&|\n()`]/).map((s) => s.trim()).filter(Boolean);
  const PREFIX = /^((\w+=\S*|time|command|exec|nice|nohup|sudo|env)\s+)+/;
  const WRITE_PROG = /^(rm|rmdir|mv|cp|tee|touch|mkdir|chmod|truncate|ln|install|rsync|dd|patch|eval)$/;
  const GIT_WRITE = /^(checkout|switch|restore|add|commit|rm|mv|clean|reset|stash|apply|am|cherry-pick|revert|merge|rebase|pull)$/;
  const GIT_INDEX_ONLY = /^(add|commit)$/; // does not change files in the working tree
  const INTERP = /^(node|python[\d.]*|perl|ruby|bash|sh|zsh|dash)$/;
  const FIND_WRITE = /^-(delete|exec|execdir|ok|okdir|fprint|fprint0|fprintf|fls)$/;
  const PNPM_WRITE = /^(add|install|i|remove|rm|uninstall|un|update|up|upgrade)$/;
  // git branch / tag / config / worktree are write commands, except these read-only forms (r = the arguments after the subcommand)
  const GIT_READ_FORM = {
    branch: (r) => r.length === 0 || (r.length === 1 && r[0] === "--show-current") || r.every((a) => /^(--list|-a|-r|--all|--remotes)$/.test(a)),
    tag: (r) => r.length >= 1 && /^(--list|-l)$/.test(r[0]) && r.slice(1).every((a) => !a.startsWith("-")),
    config: (r) => (r.length === 2 && r[0] === "--get" && !r[1].startsWith("-")) || (r.length === 1 && /^(--list|-l)$/.test(r[0])),
    worktree: () => false,
  };
  const FIX_FLAG = (a) => a === "--fix" || a.startsWith("--fix="); // --fix-dry-run does not write
  const words = (seg) => seg.replace(PREFIX, "").split(/\s+/).filter(Boolean);
  // Why a command segment is a write command, or null. indexOnly=false: git add / commit do not count (they change only the index / history).
  const bashWrite = (seg, indexOnly = true) => {
    if (seg.includes(">")) return "redirect > / >>";
    const w = words(seg);
    const prog = path.basename(w[0] || "");
    const args = w.slice(1);
    if (!prog) return null;
    if (prog === "''" || /[$\\]/.test(prog)) return "unreadable command name";
    if (WRITE_PROG.test(prog)) return prog;
    if ((prog === "sed" || prog === "perl") && args.some((a) => /^-[a-z]*i/.test(a) || a.startsWith("--in-place"))) return `${prog} -i`;
    if (prog === "find" && args.some((a) => FIND_WRITE.test(a))) return "find -delete / -exec / -fprint";
    if (prog === "xargs" && args.some((a) => WRITE_PROG.test(a) || INTERP.test(a) || /^(git|sed|perl|find)$/.test(a))) return "xargs + a write command";
    if (prog === "git") {
      let sub = "", si = -1;
      for (let i = 0; i < args.length; i++) {
        if (args[i] === "-c" || args[i] === "-C") i++;
        else if (!args[i].startsWith("-")) { sub = args[i]; si = i; break; }
      }
      if (GIT_READ_FORM[sub]) return GIT_READ_FORM[sub](args.slice(si + 1)) ? null : `git ${sub}`;
      if (GIT_WRITE.test(sub) && (indexOnly || !GIT_INDEX_ONLY.test(sub))) return `git ${sub}`;
      return null;
    }
    if (prog === "eslint" && args.some(FIX_FLAG)) return "eslint --fix";
    if (prog === "prettier" && args.some((a) => a === "--write" || a === "-w")) return "prettier --write";
    // pnpm exec x / pnpm dlx x / npx x: check the command x
    if (/^(pnpm|npm|yarn)$/.test(prog)) {
      // `pnpm lint --fix`, `pnpm lint -- --fix`: the script passes --fix / --write on to eslint / prettier
      if (args.some((a) => FIX_FLAG(a) || a === "--write")) return `${prog} … --fix / --write`;
      const i = args.findIndex((a) => a === "exec" || a === "dlx");
      if (i >= 0) return bashWrite(args.slice(i + 1).join(" "), indexOnly);
      if (prog === "pnpm") {
        let sub = "";
        for (let j = 0; j < args.length; j++) {
          if (/^(--filter|-f|-c|--dir)$/i.test(args[j])) j++;
          else if (!args[j].startsWith("-")) { sub = args[j]; break; }
        }
        if (PNPM_WRITE.test(sub)) return `pnpm ${sub}`;
      }
      return null;
    }
    // npx [npx flags] x …: check `x …` with all of x's flags
    if (/^(npx|pnpx|bunx)$/.test(prog)) {
      const j = args.findIndex((a) => !a.startsWith("-"));
      return j >= 0 ? bashWrite(args.slice(j).join(" "), indexOnly) : null;
    }
    if (INTERP.test(prog)) {
      if (args.length === 0 || args.includes("-") || args.some((a) => a.startsWith("<"))) return `${prog} reads code from stdin`;
      if (prog === "node" && args.some((a) => /^(-e|-p|-pe|-ep|--eval|--print)(=|$)/.test(a))) return "node -e";
      if (/^python/.test(prog) && args.some((a) => /^-[a-z]*c$/i.test(a))) return `${prog} -c`;
      if (/^(perl|ruby)$/.test(prog) && args.some((a) => /^-[a-z]*e/i.test(a))) return `${prog} -e`;
      if (/^(bash|sh|zsh|dash)$/.test(prog) && args.some((a) => /^-[a-z]*c$/i.test(a))) return `${prog} -c`;
    }
    return null;
  };
  // Exceptions: write commands that the agent's skill tells it to run, in the exact form.
  //   spec-writer (speckit-specify steps 3, 5): git checkout -b NNN-<kebab>; mkdir -p specs/changes/NNN-<kebab>[/checklists]
  //   planner (speckit-checklist step 6: "Create FEATURE_DIR/checklists/"): mkdir -p specs/changes/NNN-<kebab>/checklists
  // The path may be absolute (check-prerequisites.sh returns an absolute FEATURE_DIR); it must be in the right place after resolving.
  // cmd is folded, so paths in the command resolve against the folded root / cwd (rel() uses the root not folded: /Users/… ≠ /users/…)
  const relCmd = (p) => path.relative(fold(root), path.resolve(fold(cwd), p)).split(path.sep).join("/");
  const CHANGE = String.raw`\d{3}-[a-z0-9]+(-[a-z0-9]+)*`;
  const mkdirIn = (re) => (w) => w.length === 3 && w[0] === "mkdir" && w[1] === "-p" && !w[2].includes("..") && re.test(relCmd(w[2]));
  const BASH_WRITE_EXCEPTIONS = {
    "spec-writer": [
      (w) => w.length === 4 && w[0] === "git" && w[1] === "checkout" && w[2] === "-b" && new RegExp(`^${CHANGE}$`).test(w[3]),
      mkdirIn(new RegExp(`^specs/changes/${CHANGE}(/checklists)?/?$`)),
    ],
    planner: [mkdirIn(new RegExp(`^specs/changes/${CHANGE}/checklists/?$`))],
  };

  // harness.json missing or invalid: no Bash write at all (fail-closed, like Edit / Write above)
  if (CONFIG_ERR && segsU.some((s) => bashWrite(s))) block(CONFIG_MSG);

  // A Bash write to approval.json / .approved/: blocked for every agent, the main session included (git add / commit are still allowed)
  if ((APPROVAL_REF.test(pcmd) || everyPath.some((r) => APPROVAL_REF.test(r))) && segsU.some((s) => bashWrite(s, false))) {
    block(fromCode(APPROVAL_REF)
      ? HEREDOC_APPROVAL_MSG
      : `${who} may not write approval.json or .approved/ with Bash: only the user writes them, with approval.py approve in their own terminal.`);
  }

  // test-writer may delete exactly ONE test file in its area (e.g. a pointless test, after review), not chained with other commands
  const TEST_RM = new RegExp(
    String.raw`^\s*(git\s+)?rm\s+(-f\s+)?(${alt(TEST_WRITABLE_AREAS.map(fold))})\/[\w./-]+${TEST_FILE}\s*$`,
  );
  if (agent === "test-writer" && TEST_RM.test(cmd) && !cmd.includes("..")) allow();

  // code-writer, also one command only, not chained with other commands, no glob, no "..", every path in the src area:
  //   rm [-f] <one file>; git mv <file> <file>; git restore|checkout -- <file...> (undo a broken edit, bug flow)
  const SRC_FILE = new RegExp(`^(${alt(SRC_AREAS.map(fold))})\\/[^/]`);
  const srcFile = (p) => !/[*?[\]{}~]/.test(p) && !p.includes("..") && SRC_FILE.test(relCmd(p));
  if (agent === "code-writer" && segsU.length === 1 && !segsU[0].includes(">")) {
    const w = words(segsU[0]);
    const ok =
      (w[0] === "rm" && ((w.length === 2 && srcFile(w[1])) || (w.length === 3 && w[1] === "-f" && srcFile(w[2])))) ||
      (w[0] === "git" && w[1] === "mv" && w.length === 4 && srcFile(w[2]) && srcFile(w[3])) ||
      (w[0] === "git" && /^(restore|checkout)$/.test(w[1]) && w[2] === "--" && w.length > 3 && w.slice(3).every(srcFile));
    if (ok) allow();
  }

  // Subagents: no file writes with Bash (an allow-list, as for Edit/Write); only the exceptions above.
  const SPEC_ARCHIVE = ".claude/skills/spec-archive/scripts/change.py";
  if (agent !== "main") {
    if (everyPath.includes(SPEC_ARCHIVE)) block(`${who} may not run ${SPEC_ARCHIVE} (main session only, through /spec-archive).`);
    for (const seg of segsU) {
      // change.py writes specs/capabilities/: only the main session runs it (through /spec-archive)
      if (words(seg).some((t) => relCmd(t) === SPEC_ARCHIVE)) block(`${who} may not run ${SPEC_ARCHIVE} (main session only, through /spec-archive).`);
      const why = bashWrite(seg);
      if (why && !(BASH_WRITE_EXCEPTIONS[agent] || []).some((ok) => ok(words(seg)))) {
        block(`${who} may not write files with Bash (${why}: \`${seg}\`). Write files with Edit/Write, within this agent's area.`);
      }
    }
  }

  // Main session writes into specs/ with Bash -> ask (after the test/ and src/ block rules below)
  const writtenPaths = agent === "main" && segsU.some((s) => bashWrite(s, false)) ? cmdPaths(true, false) : [];
  const SPECS_DIR = /^specs(\/|$)/;
  const mentionsSpecs = pcmd.split(/[\s'"=<>|;&()`]+/).some((t) => t && SPECS_DIR.test(relCmd(t))) || writtenPaths.some((r) => SPECS_DIR.test(r));
  const mainSpecsWrite = agent === "main" && mentionsSpecs && segsU.some((s) => bashWrite(s, false));

  const writes = /(\bsed\s+-i|>|\brm\b|\brmdir\b|\bmv\b|\bcp\b|\btee\b|\btouch\b|\bmkdir\b|\bchmod\b|\btruncate\b|\bgit\s+(checkout|restore|rm|mv|clean)\b)/;
  if (!writes.test(ops) && !mainSpecsWrite) allow();

  const TEST_DIR_RE = /(^|[\s/'"=])test\//;
  if (TEST_DIR_RE.test(pcmd)) block(fromCode(TEST_DIR_RE) ? HEREDOC_TEST_MSG : "Editing / creating / deleting files in test/ with Bash is not allowed.");
  if (new RegExp(`\\b(${alt(SRC_AREAS.map(fold))})\\b`).test(pcmd) && agent !== "code-writer") {
    block(`${who} may not edit production code with Bash. Only code-writer may edit it.`);
  }
  // the same two rules on the resolved paths (writtenPaths: empty for a subagent, whose Bash writes were blocked above)
  const inArea = (areas) => new RegExp(`^(${alt(areas.map(fold))})(\\/|$)`);
  if (writtenPaths.some((r) => inArea(PACKAGES.map((p) => `${p}/test`)).test(r))) block("Editing / creating / deleting files in test/ with Bash is not allowed.");
  if (writtenPaths.some((r) => inArea(SRC_AREAS).test(r))) block(`${who} may not edit production code with Bash. Only code-writer may edit it.`);
  if (mainSpecsWrite) ask("The main session wants to write to specs/ with Bash.");
  // i flag: CLAUDE.md must match after fold too
  if (/(^|[\s'"=])(\.claude\/|\.github\/|ci\/|harness\/|k8s\/(?!agents\/(tasks|logs)\/)|CLAUDE\.md)/i.test(pcmd)) {
    if (agent === "main") ask("The main session wants to edit a harness file with Bash.");
    block(`${who} may not edit harness files.`);
  }
  if (writtenPaths.some((r) => /^((\.claude|\.github|ci|harness)(\/|$)|k8s(\/(?!agents\/(tasks|logs)(\/|$))|$)|claude\.md$)/i.test(r))) {
    ask("The main session wants to edit a harness file with Bash.");
  }
  allow();
}

allow();
