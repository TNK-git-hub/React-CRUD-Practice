#!/usr/bin/env node
// PreToolUse hook: write permissions per agent (agent_type in the hook input).
//   main session (no agent_type) -> orchestrates: does not edit src/ or test/
//   code-writer  -> edits only backend/src, frontend/src, frontend/public
//   test-writer  -> edits only <package>/test/public, frontend/test/e2e
//   spec-writer, planner -> edit only specs/changes/, .specify/feature.json (spec harness)
//   spec-writer additionally: append rows to specs/_system/{traceability,glossary,domain-model}.md
//   private-test-writer -> uses only Read/Grep/Glob/Write; reads only specs/; only creates test files (stack.testFile) in
//                          <package>/test/private; does not read src/, test/public/; no Bash (paths checked after symlinks too)
//   other agents -> write nothing
// Bash: subagents (every agent_type) never write files with Bash, only with Edit/Write (the per-agent rules above). Narrow
//   per-agent exceptions: commands the agent's skill tells it to run (BASH_WRITE_EXCEPTIONS), test-writer deletes exactly one test file,
//   code-writer rm / git mv / git restore -- exact files in the src area. Subagents do not run the spec-archive script.
//   Main session: a Bash write into specs/ -> ask the user.
// approval.json and .approved/ (an approval locked by hash): nobody writes them, the main session included; nobody runs
//   `approval.py approve` through Claude (only the user, in their own terminal); anybody may run `approval.py verify`.
//   `private_tests.py` (stale hidden tests): nobody runs it through Claude, the main session included.
// Nobody may read <package>/test/private and .env (private-test-writer included: settings.json also denies Read).
// Except private-test-writer, nobody may write <package>/test/private.
// Nobody (the main session included) runs test:private / typecheck:private / tsconfig.private through Claude (the output shows the tests);
// test / typecheck commands only follow a strict allow-list: `python3 -I .specify/scripts/harness_run.py …` as the whole command,
// from the project root (HARNESS_RUN below, every stack), the harness self-tests (SELF_TEST), and until task 5b-4 the pnpm form
// (STRICT_TEST). Any other test runner (TEST_TOOL), also in quotes or behind a wrapper (env, timeout, xargs, …), is blocked.
// Harness files (.claude/, CLAUDE.md, test config, package manifests and locks) -> ask the main session / code-writer, block every
// other agent; a config file inside a test or src area -> block for everyone. A .specify segment anywhere (except the root
// .specify/feature.json) and a package-manager command that rewrites a manifest or a lock -> ask the main session, block every
// other agent. Edit / Write rules hold on the literal path and on the path after symlinks.
// Outside the project: subagents write only in the temp dirs; the main session is asked elsewhere; site-packages / *.pth ->
// ask / block everywhere. This guard reads command strings: it is a reminder, not a lock (hooks/README.md, "What really locks").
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
const COMMAND_KEYS = ["install", "test", "gate", "lintFile", "runFiles", "private", "privateTypecheck", "excludeHidden",
  "testTypecheck", "ci"];
const PLACEHOLDERS = { install: [], test: [], gate: [], lintFile: ["file"], runFiles: ["files", "report"],
  private: ["dir", "report"], privateTypecheck: [], testTypecheck: [], ci: [] };
// the arguments that keep the hidden tests out of a run, per runner ({dir}: a hidden-test folder relative to the package);
// harness_config.py pins the same values
const EXCLUDE_HIDDEN = { vitest: ["--exclude", "**/{dir}/**"], pytest: ["--ignore-glob=*/{dir}/*"] };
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
  // excludeHidden: pinned per runner (EXCLUDE_HIDDEN), so a profile cannot turn it into a file argument or a runner flag
  const pinned = EXCLUDE_HIDDEN[s.runner];
  if (!Array.isArray(c.excludeHidden) || JSON.stringify(c.excludeHidden) !== JSON.stringify(pinned)) {
    throw new Error(`stack.commands.excludeHidden must be exactly ${JSON.stringify(pinned)} for runner ${s.runner}`);
  }
  if (c.testTypecheck !== null) checkArgv("stack.commands.testTypecheck", c.testTypecheck, "testTypecheck");
  if (c.ci !== null) checkArgv("stack.commands.ci", c.ci, "ci");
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
const HARNESS = /^(\.claude\/|\.github\/|ci\/|k8s\/(?!agents\/tasks\/)|CLAUDE\.md$|pnpm-lock\.yaml$|pnpm-workspace\.yaml$)/i;
// .specify is harness too (approval.py, red_check.py, harness_run.py, which the guard trusts by name; templates, constitution):
// a .specify path segment ANYWHERE in the project (a planted copy of the scripts is harness too). Main session -> ask, every
// other agent (code-writer included) -> block; inside a test or src area -> block for everyone. Except the root
// .specify/feature.json (SPECIFY_FEATURE), which spec-writer writes (speckit-specify).
const SPECIFY = /(^|\/)\.specify(\/|$)/i;
const SPECIFY_FEATURE = ".specify/feature.json";
// Config files of the test runners and package managers, in any folder: checked BEFORE the test and src areas. Inside a test
// or src area -> block for every role (test-writer cannot add a conftest.py or a vitest.config.ts to test/public, nor
// code-writer a package.json to src/); elsewhere -> ask the main session / code-writer, block the others.
// The names (CONFIG_NAMES) are also matched in Bash commands (BASH_CONFIG below).
const CONFIG_NAMES = String.raw`package\.json|(vite|vitest|stryker|eslint)\.config\.[\w.-]+|vitest\.(workspace|projects)\.[\w.-]+|tsconfig[\w.-]*\.json|\.npmrc|\.yarnrc[\w.-]*|\.pnpmfile\.[\w.-]+|\.eslintrc[\w.-]*|pyproject\.toml|conftest\.py|pytest\.ini|setup\.cfg|tox\.ini|noxfile\.py|uv\.lock|poetry\.lock|pipfile(\.lock)?|requirements[\w.-]*\.txt`;
const CONFIG_FILE = new RegExp(`(^|\\/)(${CONFIG_NAMES})$`, "i");
// Files Python loads at startup, in any folder (inside or outside the project, temp dirs included): main -> ask, others -> block
const SENSITIVE = /(^|\/)site-packages(\/|$)|\.pth$/i;
// Writes outside the project: subagents only in the system temp dirs; the main session is asked elsewhere (review H1f)
const TEMP_ROOTS = [...new Set([os.tmpdir(), process.env.TMPDIR, "/tmp", "/private/tmp", "/var/folders", "/private/var/folders"]
  .filter(Boolean)
  .flatMap((d) => {
    const out = [path.resolve(d)];
    try {
      out.push(fs.realpathSync.native(d));
    } catch {
      // a temp root that does not exist on this system
    }
    return out;
  })
  .map((d) => fold(d.replace(/\/+$/, ""))))];
const underDir = (abs, dir) => abs === dir || abs.startsWith(`${dir}/`);
const isTemp = (abs) => TEMP_ROOTS.some((d) => underDir(fold(abs), d));
// The project root after symlinks, and an absolute path after symlinks: realpath of its nearest existing ancestor + the
// part that does not exist yet. Broken symlink on the way -> null.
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
    return null;
  }
};

// ---------- private-test-writer: writes hidden tests from the spec only ----------
const PTW = "private-test-writer";
const PTW_TOOLS = ["Read", "Grep", "Glob", "Write"];
const PTW_READABLE = /^specs(\/|$)/;
// compared on the unfolded path (exact lowercase on disk, see ptwPathOk): built from the areas as written; the file part is a
// test file of the stack profile (stack.testFile, grouped: TEST_FILE)
const PTW_WRITABLE = new RegExp(`^(${alt(PRIVATE_AREAS)})\\/[\\w./-]+${TEST_FILE}$`);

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
    block(`${PTW} may only create test files (stack.testFile ${CFG ? CFG.stack.testFile : "?"}) in ${PRIVATE_AREAS.map((a) => `${a}/`).join(" or ")} (may not write ${target ? rel(target) : "(no file_path)"}).`);
  }
  if (!target) allow();
  // Every rule is applied to the literal path AND to the path after symlinks (realish): the stricter decision wins, so a
  // symlink cannot carry a write from an allowed place into a forbidden one. A broken symlink on the way blocks.
  const litAbs = path.resolve(cwd, target);
  const realAbs = realish(litAbs);
  if (realAbs === null) block(`${who} may not write through a broken symlink (${rel(target)}).`);
  const OK = [0, ""];
  const askD = (m) => [1, m];
  const blockD = (m) => [2, m];
  const decide = (abs, r) => {
    const outside = r === ".." || r.startsWith("../") || path.isAbsolute(r);
    if (!outside) {
      if (ENV.test(r)) return blockD("Nobody may edit .env files.");
      if (PRIVATE.test(r)) return blockD("Nobody may edit test/private.");
      if (APPROVAL.test(r)) return blockD(`${who} may not edit ${r}: only the user writes it, with approval.py approve in their own terminal.`);
    }
    if (SENSITIVE.test(fold(abs))) {
      return agent === "main" ? askD(`${who} wants to write ${abs} (site-packages / .pth: Python loads it at startup).`)
        : blockD(`${who} may not write ${abs} (site-packages / .pth: Python loads it at startup).`);
    }
    if (outside) {
      if (isTemp(abs)) return OK; // e.g. the scratchpad
      return agent === "main" ? askD(`${who} wants to write ${abs}, outside the project and the temp dirs.`)
        : blockD(`${who} may write outside the project only in the temp dirs (not ${abs}).`);
    }
    const inArea = TEST_ANY.test(r) || SRC.test(r);
    if (CONFIG_FILE.test(r)) {
      if (inArea) return blockD(`${who} may not create or edit the config file ${r} inside a test or src area (test runner / package manager: harness).`);
      return agent === "main" || agent === "code-writer" ? askD(`${who} wants to edit the config file ${r} (test runner / package manager: harness).`)
        : blockD(`${who} may not edit the config file ${r} (test runner / package manager: harness).`);
    }
    if (SPECIFY.test(r) && r !== SPECIFY_FEATURE) {
      if (agent === "main" && !inArea) return askD(`${who} wants to edit the harness file ${r}.`);
      return blockD(`${who} may not edit ${r} (.specify is harness, in any folder).`);
    }
    if (TEST_ANY.test(r)) {
      return agent === "test-writer" && TEST_WRITABLE.test(r) ? OK
        : blockD(`${who} may not edit ${r}. Only test-writer may write to ${TEST_WRITABLE_AREAS.join(", ")}.`);
    }
    if (SRC.test(r)) return agent === "code-writer" ? OK : blockD(`${who} may not edit ${r}. Only code-writer may edit production code.`);
    if (HARNESS.test(r)) {
      return agent === "main" || agent === "code-writer" ? askD(`${who} wants to edit the harness file ${r}.`)
        : blockD(`${who} may not edit the harness file ${r}.`);
    }
    // Spec harness: spec-writer / planner only write the spec of the change in progress.
    // The allow_paths.py hook in their frontmatter narrows it further (e.g. the planner may only Edit a few sections of spec.md).
    if ((agent === "spec-writer" || agent === "planner") && SPEC_WRITABLE.test(r)) return OK;
    if (agent === "spec-writer" && SPEC_SYSTEM_APPEND.test(r)) return OK;
    if (agent === "main") return OK;
    return blockD(`${who} may not edit ${r} (outside this agent's area).`);
  };
  const rReal = fold(path.relative(rootReal, realAbs).split(path.sep).join("/"));
  const [rank, msg] = [decide(litAbs, rel(target)), decide(realAbs, rReal)].sort((a, b) => b[0] - a[0])[0];
  if (rank === 2) block(msg);
  if (rank === 1) ask(msg);
  allow();
}

// ---------- Read / Grep / Glob ----------
if (["Read", "Grep", "Glob"].includes(tool)) {
  const target = input.file_path || input.path || "";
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
  // rootReal and realish (top of the file): a broken symlink on the way gives null, the token is kept as it is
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
  const HARNESS_RUN_FORM = "`python3 -I .specify/scripts/harness_run.py test [--pkg " + PACKAGES.join("|") + "] [--scenario <scenario ID>] [" +
    TEST_WRITABLE_AREAS.map((a) => `${a}/…`).join(" | ") + "] | check | ci | typecheck-tests [--pkg <package>]`";
  const HEREDOC_TEST_MSG = `Code in a heredoc mentions test/ (it may read, run or write tests). Run tests with ${HARNESS_RUN_FORM}; for anything else, ask the user.`;
  const HEREDOC_APPROVAL_MSG = "Code in a heredoc may write approval files. Read the approval state with `python3 .specify/scripts/approval.py verify ...`; for anything else, ask the user.";

  // Drop heredoc bodies, quoted strings and harmless redirects: a commit message or a quoted string is not blocked by mistake.
  // Used for every check below, except the test/private path check (run on the raw command, so that `cat "…"` does not slip through).
  // stripHeredocs drops only the BODY: the rest of the line that opens it (`| python3`, `> path`) stays visible.
  const ops = stripHeredocs(cmd, true)
    .replace(/'[^']*'|"[^"]*"/g, "''")
    .replace(/\d?>&\d/g, "")
    .replace(/[\d&]?>>?\s*\/dev\/null/g, "");
  // Like ops, but quotes around strings of safe characters only are removed ("specs/a" -> specs/a, 'rm' -> rm, "pytest" -> pytest):
  // so command names and paths in quotes can be read. Strings with spaces, > ; | & $ ` still become '' as in ops.
  const opsU = stripHeredocs(cmd, true)
    .replace(/'([\w./:@+=,-]*)'|"([\w./:@+=,-]*)"/g, "$1$2")
    .replace(/'[^']*'|"[^"]*"/g, "''")
    .replace(/\d?>&\d/g, "")
    .replace(/[\d&]?>>?\s*\/dev\/null/g, "");
  const segmentsOf = (text) => text.split(/&&|\|\||\$\(|[;&|\n()`]/).map((s) => s.trim()).filter(Boolean);

  // Hidden tests: the output of vitest / tsc prints the test code as is. Nobody runs them through Claude, the main session included;
  // the user runs them in their own terminal. The hook only sees the raw command, so `bash k8s/agents/dispatch.sh …` still runs run_private.
  if (/test:private|typecheck:private|tsconfig\.private/.test(ops)) {
    block("Do not run hidden (private) tests through Claude (the output shows the content of the tests). The user runs `pnpm test:private` / `pnpm typecheck:private` in their own terminal.");
  }
  if (/test\/private/.test(pcmd)) block(fromCode(/test\/private/) ? HEREDOC_TEST_MSG : "Reading or running test/private through Claude is not allowed.");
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
  // 1. harness_run.py (HARNESS_RUN), every stack: the one way to run tests, the gate, CI and the test type check. The grammar is
  //    the one harness_run.py checks again itself: no runner flag passes through; a path is an area of test/public or test/e2e,
  //    relative to the project root, without ".."; a scenario ID; a package.
  // 2. The harness self-tests (SELF_TEST): `python3 -m unittest discover -s <harness script folder> [-v|-q|-p <pattern>]`.
  // 3. STRICT_TEST, the pnpm form (remove in 5b-4: the pod, k8s/agents/run.sh, still uses it). vitest filters files by a substring
  //    of the path (`pnpm test a` also runs hidden tests with an "a" in them), so an argument may only be a path starting with
  //    test/public/ (optionally prefixed with backend/ frontend/) or a flag (a value without "/", ".."). A pnpm/npx/… command
  //    segment with a quoted string or "$" must match the pattern too (blocks `pnpm "test:pri"vate`, `pnpm $X`).
  // Every other test runner is blocked: a FIXED list (TEST_TOOL), not taken from the stack profile, so that switching the profile
  // cannot open a runner: vitest, jest, mocha, tsc, pytest, py.test, tox, nox; python -m pytest|unittest|tox|nox; uv / poetry /
  // pipenv / pdm / hatch run (pipx run, uvx, hatch test) followed by one of them; through npx / pnpm exec / pnpm dlx too.
  const JS_TOOL = /^(pnpm|pnpx|npx|npm|yarn|bunx?|vitest|tsc)$/;
  const PKG_ALT = alt(PACKAGES.map(fold));
  const ARG = String.raw`(--|--?[\w.-]+(=(?![^\s]*\.\.)[\w.:,@+*-]+)?|((${PKG_ALT})\/)?(${alt(PKG_TEST_DIRS.map(fold))})\/[\w./-]*)`;
  const STRICT_TEST = new RegExp( // remove in 5b-4
    String.raw`^pnpm(\s+--filter[\s=](${PKG_ALT}))?(\s+run)?\s+(test|typecheck|typecheck:test|ci:local)(\s+${ARG})*$`,
  );
  // no i flag: the scenario ID accepts both cases here (fold), harness_run.py checks the exact one
  const HR_ID = String.raw`[A-Za-z]{2,5}-\d{3}-[Ss]\d+`;
  const HR_PATH = String.raw`(?![^\s]*\.\.)(${alt(TEST_WRITABLE_AREAS.map(fold))})(\/[\w.-]+)*\/?`;
  const HR_ARG = String.raw`(--pkg[\s=](${PKG_ALT})|--scenario[\s=]${HR_ID}|${HR_PATH})`;
  // The WHOLE command, nothing before it (no export / cd / VAR= / alias / function / `;` / `&&`), at most `2>&1` and one
  // `| tail -n N` or `| head -n N` after it, on one line, from the project root (the hook's cwd). -I (isolated mode: no
  // PYTHONPATH / PYTHONSTARTUP / user site-packages, no script folder on sys.path) is checked case-sensitively on the raw
  // command (-i is interactive mode), the rest on the folded command.
  const HARNESS_RUN = new RegExp(String.raw`^python3\s+-i\s+(\.\/)?\.specify\/scripts\/harness_run\.py\s+(test(\s+${HR_ARG})*|check|ci|typecheck-tests(\s+--pkg[\s=](${PKG_ALT}))?)(\s+2>&1)?(\s*\|\s*(tail|head)\s+-n\s+\d+)?$`, "i");
  const SELF_TEST = /^(harness_require_pytest=1\s+)?python3?\s+-m\s+unittest\s+discover\s+-s\s+(\.specify\/scripts|\.claude\/hooks|\.claude\/skills\/[\w-]+\/scripts)(\s+(-v|-q|-p\s+[\w.*-]+))*$/i;
  const TEST_TOOL = /^(vitest|jest|mocha|tsc|pytest|py\.test|tox|nox)$/;
  const PY_EXE = /^python[\d.]*$/;
  const pyTestModule = (a) => a.some((x, i) => (x === "-m" && /^(pytest|unittest|tox|nox)$/.test(a[i + 1] || "")) || /^-m(pytest|unittest|tox|nox)$/.test(x));
  const firstArg = (a) => a.find((x) => !x.startsWith("-"));
  const splitWords = (s) => s.split(/\s+/).filter(Boolean);
  // Wrappers that run the command after them (review H2), with their options that take a value in the next word
  const WRAPPERS = {
    env: /^(-u|--unset|-c|--chdir|-s|--split-string)$/i,
    timeout: /^(-s|--signal|-k|--kill-after)$/,
    nice: /^(-n|--adjustment)$/,
    stdbuf: /^(-i|-o|-e|--input|--output|--error)$/,
    ionice: /^(-c|--class|-n|--classdata)$/,
    caffeinate: /^(-t|-w)$/,
    xargs: /^(-i|-n|-p|-l|-s|-d|-e|-a|--max-args|--max-procs|--max-lines|--delimiter|--eof|--arg-file|--replace)$/i,
    sudo: /^(-u|-g|-h|-p|-c|-d|-r|-t)$/i,
    doas: /^(-u|-c)$/,
    time: /^(-f|--format|-o|--output)$/,
    nohup: /^$/,
    command: /^$/,
    exec: /^-a$/,
    builtin: /^$/,
  };
  // The words of the command a segment really runs: VAR=value prefixes and the wrappers above removed, recursively
  const unwrap = (w0) => {
    let w = w0;
    for (let hop = 0; hop < 10; hop++) {
      while (w.length && /^\w+=/.test(w[0])) w = w.slice(1);
      const p = path.basename(w[0] || "");
      if (!Object.hasOwn(WRAPPERS, p)) return w;
      if (p === "command" && /^-[vV]/.test(w[1] || "")) return []; // command -v: a lookup, runs nothing
      let i = 1;
      while (i < w.length && (w[i].startsWith("-") || (p === "env" && /^\w+=/.test(w[i])))) {
        if (WRAPPERS[p].test(w[i])) i++;
        i++;
      }
      if (p === "timeout") i++; // the duration
      w = w.slice(i);
    }
    return w;
  };
  // w: the words of a segment. True when it runs a test runner of the fixed list.
  const runsTestTool = (w0) => {
    let w = unwrap(w0);
    for (let hop = 0; hop < 4 && w.length; hop++, w = unwrap(w)) {
      const p = path.basename(w[0]);
      const a = w.slice(1);
      if (TEST_TOOL.test(p)) return true;
      if (PY_EXE.test(p)) return pyTestModule(a) || TEST_TOOL.test(path.basename(firstArg(a) || ""));
      if (/^(uv|poetry|pipenv|pdm|hatch|pipx)$/.test(p)) {
        if (p === "hatch" && firstArg(a) === "test") return true;
        const i = a.indexOf("run");
        if (i < 0) return false;
        const rest = a.slice(i + 1);
        return rest.some((x) => TEST_TOOL.test(path.basename(x))) || pyTestModule(rest);
      }
      if (/^(npx|pnpx|bunx|uvx)$/.test(p)) {
        const j = a.findIndex((x) => !x.startsWith("-"));
        w = j >= 0 ? a.slice(j) : [];
        continue;
      }
      if (/^(pnpm|npm|yarn)$/.test(p)) {
        const j = a.findIndex((x) => x === "exec" || x === "dlx");
        w = j >= 0 ? a.slice(j + 1) : [];
        continue;
      }
      if (p === "node") return a.some((x) => /(^|\/)(vitest|tsc|jest|mocha|pytest)(\.[cm]?js)?$/.test(x));
      return false;
    }
    return false;
  };
  // the segment runs harness_run.py: python[3] <flags> …/harness_run.py, or the script itself
  const runsHarnessRun = (w0) => {
    const w = unwrap(w0);
    const p = path.basename(w[0] || "");
    return p === "harness_run.py" || (PY_EXE.test(p) && path.basename(firstArg(w.slice(1)) || "") === "harness_run.py");
  };
  const segments = segmentsOf(ops);
  const segmentsU = segmentsOf(opsU);
  // harness_run.py: the whole command (HARNESS_RUN) and the cwd is the project root, or block
  if ([...segments, ...segmentsU].some((s) => runsHarnessRun(splitWords(s)))) {
    const cwdIsRoot = (() => {
      try {
        return fold(fs.realpathSync.native(cwd)) === fold(rootReal);
      } catch {
        return false;
      }
    })();
    if (!cwdIsRoot) block(`harness_run.py runs only from the project root (the cwd is ${cwd}). Run ${HARNESS_RUN_FORM} from ${root}.`);
    const whole = rawCmd.trim();
    if (!/[\n\r]/.test(whole) && /^python3\s+-I\s/.test(whole) && HARNESS_RUN.test(cmd.trim())) allow();
    block(`harness_run.py command not in the allowed form: \`${whole}\`. Use only ${HARNESS_RUN_FORM} as the whole command (nothing before it; after it only \`2>&1\` and one \`| tail -n N\` or \`| head -n N\`; no other option, no quotes, no "..").`);
  }
  let testSegments = 0;
  const jsTestLike = (w) => {
    const prog = path.basename(w[0] || "");
    const inner = w.join(" ");
    return (JS_TOOL.test(prog) && (/\b(test|typecheck|vitest|tsc)\b/.test(inner) || /''|\$/.test(inner) || prog === "vitest" || prog === "tsc")) ||
      (prog === "node" && /\b(vitest|tsc)\b/.test(inner));
  };
  // the pnpm form (ops: quoted strings are ''): the command behind any wrapper is checked, the segment itself must match
  for (const seg of segments) {
    if (!jsTestLike(unwrap(splitWords(seg)))) continue;
    if (!STRICT_TEST.test(seg)) {
      block(`Test / typecheck command not in the allowed form: \`${seg}\`. Run tests with ${HARNESS_RUN_FORM}. (Until task 5b-4 also: \`pnpm [--filter ${PACKAGES.join("|")}] test|typecheck|typecheck:test|ci:local [${PKG_TEST_DIRS.map((d) => `${d}/…`).join(" | ")}] [--flag]\`.)`);
    }
    testSegments++;
  }
  // every other runner (opsU: "pytest" in quotes is read as pytest), behind wrappers too
  for (const seg of segmentsU) {
    const w = splitWords(seg);
    if (jsTestLike(unwrap(w)) && STRICT_TEST.test(seg)) continue; // the pnpm form, counted above
    if (!runsTestTool(w)) continue;
    if (SELF_TEST.test(seg)) {
      testSegments++;
      continue;
    }
    block(`Test runner not allowed: \`${seg}\`. Run tests only with ${HARNESS_RUN_FORM}. The harness self-tests: \`python3 -m unittest discover -s .specify/scripts|.claude/hooks|.claude/skills/<skill>/scripts [-v] [-p <pattern>]\`.`);
  }
  if (segments.length === 1 && testSegments === 1) allow();

  // ---- Package-manager commands that rewrite a manifest or a lock file: harness edits (main -> ask, every other agent -> block) ----
  // pnpm|npm|yarn add/remove/rm/uninstall/un/update/up/upgrade/dedupe/import, install|i (unless --frozen-lockfile / --immutable;
  // `npm install` has no such flag: npm ci is the frozen one), npm pkg set|delete|fix; uv add/remove/lock/init, uv sync / uv run
  // (they re-lock unless --locked / --frozen); poetry add/remove/lock/update/install/sync/init (install and sync write poetry.lock
  // when it is missing, and no flag forbids it); pdm add/remove/lock/update/init, pdm install (unless --frozen-lockfile);
  // pipenv install/uninstall/lock/update/upgrade (pipenv sync installs from the lock only).
  const PM_VALUE_FLAGS = /^(--filter|-f|-c|--dir|--prefix|--directory|--project|--cwd)$/i;
  // corepack <pm> …: the same as <pm> …; corepack use / up: they write the packageManager field of package.json.
  // pnpm|npm|yarn config set|delete|edit: they write .npmrc / .yarnrc. Bare `yarn` (no subcommand) is `yarn install`.
  // A flag set to false / 0 / no / off (--frozen-lockfile=false) is not set.
  // Returns [subcommand, the words after it, the words before it].
  const pmSub = (a) => {
    for (let j = 0; j < a.length; j++) {
      if (PM_VALUE_FLAGS.test(a[j])) j++;
      else if (!a[j].startsWith("-")) return [a[j], a.slice(j + 1), a.slice(0, j)];
    }
    return ["", [], a];
  };
  const manifestRewrite = (seg) => {
    let w = unwrap(words(seg));
    let p = path.basename(w[0] || "");
    if (p === "corepack") {
      const [sub] = pmSub(w.slice(1));
      if (/^(use|up)$/.test(sub)) return `corepack ${sub} (writes packageManager in package.json)`;
      const j = w.indexOf(sub);
      if (!/^(pnpm|pnpx|npm|npx|yarn|yarnpkg)$/.test(sub)) return null;
      w = w.slice(j);
      p = sub === "yarnpkg" ? "yarn" : sub;
    }
    let [sub, rest, before] = pmSub(w.slice(1));
    const all = [...before, ...rest];
    const has = (...flags) => all.some((x) => flags.some((f) => x === f || (x.startsWith(`${f}=`) && !/^(false|0|no|off)$/i.test(x.slice(f.length + 1)))));
    if (/^(pnpm|npm|yarn)$/.test(p)) {
      if (p === "yarn" && sub === "workspace") [sub, rest] = pmSub(rest.slice(1));
      if (p === "yarn" && sub === "" && !has("--version", "-v", "--help", "-h") && !has("--immutable", "--frozen-lockfile")) {
        return "yarn (= yarn install, may rewrite the lock file)";
      }
      if (/^(add|remove|rm|uninstall|un|update|up|upgrade|dedupe|import)$/.test(sub)) return `${p} ${sub}`;
      if (/^(install|i)$/.test(sub) && (p === "npm" || !has("--frozen-lockfile", "--immutable"))) return `${p} ${sub} (may rewrite the lock file)`;
      if (p === "npm" && sub === "pkg" && /^(set|delete|fix)$/.test(rest[0] || "")) return `npm pkg ${rest[0]}`;
      if (sub === "config" && /^(set|delete|edit|rm|unset)$/.test(rest[0] || "")) return `${p} config ${rest[0]} (writes .npmrc / .yarnrc)`;
      return null;
    }
    if (p === "uv") {
      if (/^(add|remove|lock|init)$/.test(sub)) return `uv ${sub}`;
      if (/^(sync|run)$/.test(sub) && !has("--locked", "--frozen")) return `uv ${sub} without --locked / --frozen (re-locks)`;
      return null;
    }
    if (p === "poetry" && /^(add|remove|lock|update|install|sync|init)$/.test(sub)) return `poetry ${sub}`;
    if (p === "pdm") {
      if (/^(add|remove|lock|update|init)$/.test(sub)) return `pdm ${sub}`;
      if (sub === "install" && !has("--frozen-lockfile", "--frozen")) return "pdm install without --frozen-lockfile";
      return null;
    }
    if (p === "pipenv" && /^(install|uninstall|lock|update|upgrade)$/.test(sub)) return `pipenv ${sub}`;
    return null;
  };

  // ---- Commands that write files with Bash ----
  // Like ops, but quotes around strings of safe characters only are removed ("specs/a" -> specs/a, 'rm' -> rm): so command names
  // and paths in quotes can be read. Strings with spaces, > ; | & $ ` still become '' as in ops.
  // opsU: defined with ops above
  const segsU = segmentsU;
  const PREFIX = /^((\w+=\S*|time|command|exec|nice|nohup|sudo|env)\s+)+/;
  const WRITE_PROG = /^(rm|rmdir|mv|cp|tee|touch|mkdir|chmod|truncate|ln|link|install|rsync|dd|patch|eval)$/;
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
  // A package-manager command that rewrites a manifest or a lock file (manifestRewrite above): a harness edit
  for (const seg of segsU) {
    const why = manifestRewrite(seg);
    if (!why) continue;
    if (agent === "main") ask(`The main session wants to run \`${seg}\` (${why}): it rewrites a package manifest or a lock file (harness).`);
    block(`${who} may not run \`${seg}\` (${why}): it rewrites a package manifest or a lock file (harness).`);
  }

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
  if (APPROVAL_REF.test(pcmd) && segsU.some((s) => bashWrite(s, false))) {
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
  const mentionsSpecs = pcmd.split(/[\s'"=<>|;&()`]+/).some((t) => t && /^specs(\/|$)/.test(relCmd(t)));
  const mainSpecsWrite = agent === "main" && mentionsSpecs && segsU.some((s) => bashWrite(s, false));

  // Main session: a Bash write whose target is outside the project and the temp dirs, or a site-packages / .pth file
  // anywhere -> ask (review H1f; subagents never write with Bash, see above). Targets: redirects, tee, the destination of
  // cp / mv / ln / link / install / rsync, the arguments of rm / rmdir / mkdir / touch / truncate / chmod / chown, the
  // files of sed -i / perl -i, dd of=. ~ and $HOME are the home folder; another unknown $VAR is not judged.
  const HOME_DIR = os.homedir();
  const targetTokens = (seg) => {
    const out = [...seg.matchAll(/>>?\s*([^\s<>|;&()`]+)/g)].map((m) => m[1]);
    const w = words(seg);
    const p = path.basename(w[0] || "");
    const args = w.slice(1).filter((a) => !a.startsWith("-") && !/[<>]/.test(a));
    if (p === "tee") out.push(...args);
    if (/^(cp|mv|ln|link|install|rsync)$/.test(p) && args.length) out.push(args[args.length - 1]);
    if (/^(rm|rmdir|mkdir|touch|truncate|chown)$/.test(p)) out.push(...args);
    if (p === "chmod") out.push(...args.slice(1));
    if ((p === "sed" || p === "perl") && w.some((a) => /^-[a-z]*i/i.test(a))) out.push(...args.slice(1));
    if (p === "dd") out.push(...w.filter((a) => a.startsWith("of=")).map((a) => a.slice(3)));
    return out;
  };
  const resolveTarget = (t) => {
    if (!t || t === "''") return null;
    let p = t;
    if (p === "~" || p.startsWith("~/")) p = HOME_DIR + p.slice(1);
    else if (/^\$\{?home\}?(\/|$)/i.test(p)) p = HOME_DIR + p.replace(/^\$\{?home\}?/i, "");
    else if (p.startsWith("$")) {
      const v = /^\$\{?(\w+)\}?/.exec(p);
      const key = v && Object.keys(vars).find((k) => fold(k) === fold(v[1]));
      if (!key) return null;
      p = vars[key] + p.slice(v[0].length);
    }
    const abs = path.resolve(cwd, p);
    return realish(abs) || abs;
  };
  let mainOutside = "";
  const realTargets = []; // write targets inside the project after symlinks (relative to the root): judged like pcmd below
  for (const t of segsU.flatMap(targetTokens)) {
    const abs = resolveTarget(t);
    if (!abs || /^\/dev(\/|$)/.test(abs)) continue;
    const r = path.relative(fold(rootReal), fold(abs)).split(path.sep).join("/");
    const inside = r === "" || (!r.startsWith("..") && !path.isAbsolute(r));
    if (inside) realTargets.push(r);
    if (mainOutside || agent !== "main") continue;
    if (SENSITIVE.test(fold(abs))) mainOutside = `${abs} (site-packages / .pth: Python loads it at startup)`;
    else if (!inside && !isTemp(abs)) mainOutside = `${abs} (outside the project and the temp dirs)`;
  }
  if (realTargets.some((r) => PRIVATE.test(r))) block("Writing into test/private (through a symlink) is not allowed.");
  // pcmd plus the real write targets: a write through a symlink (docs/link -> .claude) is judged where it lands
  const pcmdW = [pcmd, ...realTargets].join(" ");

  // ln / link (symlinks, hard links) are writes for every role (review M3a)
  const writes = /(\bsed\s+-i|>|\brm\b|\brmdir\b|\bmv\b|\bcp\b|\btee\b|\btouch\b|\bmkdir\b|\bchmod\b|\btruncate\b|\bln\b|\blink\b|\bgit\s+(checkout|restore|rm|mv|clean)\b)/;
  if (!writes.test(ops) && !mainSpecsWrite && !mainOutside) allow();

  const TEST_DIR_RE = /(^|[\s/'"=])test\//;
  if (TEST_DIR_RE.test(pcmdW)) block(fromCode(TEST_DIR_RE) ? HEREDOC_TEST_MSG : "Editing / creating / deleting files in test/ with Bash is not allowed.");
  if (new RegExp(`\\b(${alt(SRC_AREAS.map(fold))})\\b`).test(pcmdW) && agent !== "code-writer") {
    block(`${who} may not edit production code with Bash. Only code-writer may edit it.`);
  }
  if (mainSpecsWrite) ask("The main session wants to write to specs/ with Bash.");
  // i flag: CLAUDE.md must match after fold too. A .specify path segment anywhere, except the root .specify/feature.json
  // (relative or absolute); the config names (CONFIG_NAMES) in any folder.
  const BASH_HARNESS = /(^|[\s'"=])(\.claude\/|\.github\/|ci\/|k8s\/(?!agents\/(tasks|logs)\/)|CLAUDE\.md)/i;
  const END = String.raw`(?=$|[\s'"<>;&|)\x60])`;
  const pcmdNoFeature = pcmdW
    .replace(new RegExp(String.raw`(^|[\s'"=])\.specify\/feature\.json${END}`, "gi"), "$1")
    .replace(new RegExp(`${reEsc(fold(rootReal))}\\/\\.specify\\/feature\\.json${END}`, "gi"), "");
  const BASH_SPECIFY = new RegExp(String.raw`(^|[\s'"=/])\.specify(\/|${END})`, "i");
  const BASH_CONFIG = new RegExp(String.raw`(^|[\s'"=/])(${CONFIG_NAMES})${END}`, "i");
  if (BASH_HARNESS.test(pcmdW) || BASH_SPECIFY.test(pcmdNoFeature) || BASH_CONFIG.test(pcmdW)) {
    if (agent === "main") ask("The main session wants to edit a harness file with Bash.");
    block(`${who} may not edit harness files.`);
  }
  if (mainOutside) ask(`The main session wants to write ${mainOutside} with Bash.`);
  allow();
}

allow();
