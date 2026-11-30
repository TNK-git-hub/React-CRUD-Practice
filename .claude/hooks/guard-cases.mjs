#!/usr/bin/env node
// Test suite for guard.mjs: feeds fake PreToolUse inputs to the real hook and checks allow / block.
// Builds a throwaway project tree in the OS temp dir (specs/, src/, public and private test folders, symlinks)
// and points CLAUDE_PROJECT_DIR at it. Never reads or writes the repo's own test folders.
// Usage: node .claude/hooks/guard-cases.mjs [path/to/guard.mjs]    (CI: job spec-check)
// Runs every case twice: as is, and with GUARD_CASE_INSENSITIVE=1 (forces the guard's case-folding branch on, so a
// case-sensitive Linux runner checks it too). The case-change cases run when the temp dir's file system ignores case,
// and always in the forced run.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const GUARD = path.resolve(process.argv[2] || path.join(here, "guard.mjs"));
const FAKE = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cases-")));
const OUTSIDE = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-outside-")));

const mk = (p, body = "x") => {
  fs.mkdirSync(path.dirname(path.join(FAKE, p)), { recursive: true });
  fs.writeFileSync(path.join(FAKE, p), body);
};
const PRIV = ["backend", "test", "private"].join("/");
const FE_PRIV = ["frontend", "test", "private"].join("/");
mk("specs/changes/002-x/spec.md");
mk("specs/_system/nfr.md");
mk("backend/src/app.ts");
mk("backend/test/public/a.test.ts");
mk(`${PRIV}/existing.test.ts`);
fs.symlinkSync("../backend/src/app.ts", path.join(FAKE, "specs/out-link.md")); // file symlink out of specs
fs.symlinkSync("../backend/src", path.join(FAKE, "specs/dir-link")); // dir symlink out of specs
fs.symlinkSync("/nonexistent/nowhere.md", path.join(FAKE, "specs/dangling.md"));
fs.symlinkSync("../../src", path.join(FAKE, `${PRIV}/escape`)); // dir symlink from private to src
fs.symlinkSync("/nonexistent/x.test.ts", path.join(FAKE, `${PRIV}/dangle.test.ts`));
fs.symlinkSync(path.join(FAKE, PRIV), path.join(OUTSIDE, "plink")); // symlink outside the project -> private tests
// Edit / Write through a symlink is judged on the realpath too (review M3 / H1e)
fs.mkdirSync(path.join(FAKE, "docs"), { recursive: true });
fs.symlinkSync("../../src", path.join(FAKE, "backend/test/public/to-src")); // test area -> src
fs.symlinkSync("../test/private", path.join(FAKE, "backend/src/to-private")); // src -> hidden tests
fs.symlinkSync("../.claude", path.join(FAKE, "docs/to-claude")); // docs -> harness
fs.symlinkSync(os.homedir(), path.join(FAKE, "backend/src/to-home")); // src -> the home folder (outside, not a temp dir)
fs.symlinkSync(OUTSIDE, path.join(FAKE, "backend/src/to-tmp")); // src -> a temp dir (outside)
fs.symlinkSync("/nonexistent/x.ts", path.join(FAKE, "backend/src/dangle.ts")); // broken symlink
const HOME = os.homedir();
// The agent areas come from .claude/harness.json: the fake project gets the repo's own file
const REAL_CONFIG = fs.readFileSync(path.join(here, "..", "harness.json"), "utf8");
mk(".claude/harness.json", REAL_CONFIG);
// Fail-closed: more fake projects whose harness.json is missing, broken JSON, or does not follow the schema
// (version 1, no stack, or a stack profile that breaks a rule of harness_config.check_stack)
const REAL = JSON.parse(REAL_CONFIG);
const withStack = (change) => {
  const c = JSON.parse(REAL_CONFIG);
  change(c.stack, c);
  return JSON.stringify(c);
};
const V1 = JSON.stringify({ version: 1, packages: REAL.packages, areas: REAL.areas, testFile: REAL.stack.testFile });
const { stack: _dropped, ...NO_STACK } = REAL;
const BAD_CONFIGS = [
  ["missing", null],
  ["broken-json", "{not json"],
  ["v1-schema", V1],
  ["v3-schema", JSON.stringify({ ...REAL, version: 3 })],
  ["no-stack", JSON.stringify(NO_STACK)],
  ["stack-not-object", JSON.stringify({ ...REAL, stack: "ts-pnpm-vitest" })],
  ["stack-missing-key", withStack((s) => { delete s.runner; })],
  ["stack-unknown-key", withStack((s) => { s.extra = 1; })],
  ["stack-bad-runner", withStack((s) => { s.runner = "jest"; })],
  ["stack-bad-testFile", withStack((s) => { s.testFile = "("; })],
  ["stack-bad-appMarker", withStack((s) => { s.appMarker = "../package.json"; })],
  ["stack-shell-string", withStack((s) => { s.commands.test = "pnpm test"; })],
  ["stack-shell-argv", withStack((s) => { s.commands.test = ["sh", "-c", "pnpm test"]; })],
  ["stack-env-wrapper", withStack((s) => { s.commands.gate[0].argv = ["env", "pnpm", "lint"]; })],
  ["stack-inline-code", withStack((s) => { s.commands.install = ["python3", "-B", "-c", "print(1)"]; })],
  ["stack-unknown-placeholder", withStack((s) => { s.commands.private = [...s.commands.private, "{secret}"]; })],
  ["stack-missing-placeholder", withStack((s) => { s.commands.runFiles = s.commands.runFiles.filter((a) => a !== "{files}"); })],
  ["stack-lint-unknown-package", withStack((s) => { s.commands.lintFile.package = "docs"; })],
  ["stack-empty-gate", withStack((s) => { s.commands.gate = []; })],
  // the commands added by task 5b-2 (excludeHidden, testTypecheck, ci): required, and checked
  ["stack-old-command-keys", withStack((s) => { delete s.commands.excludeHidden; delete s.commands.testTypecheck; delete s.commands.ci; })],
  ...[
    ["exclude-no-dir", ["--exclude", "x"], null, null],
    ["exclude-files", ["--exclude", "{dir}", "{files}"], null, null],
    ["exclude-empty", [], null, null],
    ["exclude-string", "--exclude {dir}", null, null],
    ["typecheck-shell", ["--exclude", "{dir}"], ["sh", "-c", "pnpm typecheck:test"], null],
    ["ci-string", ["--exclude", "{dir}"], null, "pnpm ci:local"],
    ["ci-placeholder", ["--exclude", "{dir}"], null, ["pnpm", "{dir}"]],
  ].map(([name, excludeHidden, testTypecheck, ci]) =>
    [`stack-${name}`, withStack((s) => { Object.assign(s.commands, { excludeHidden, testTypecheck, ci }); })]),
  // L2: excludeHidden is pinned per runner (vitest ["--exclude", "**/{dir}/**"], pytest ["--ignore-glob=*/{dir}/*"])
  ...[
    ["vitest-dir-as-file", ["{dir}"]],
    ["vitest-extra-arg", ["--exclude", "**/{dir}/**", "test/private"]],
    ["vitest-other-glob", ["--exclude", "{dir}/a/**"]],
    ["vitest-equals-form", ["--exclude=**/{dir}/**"]],
    ["vitest-pytest-form", ["--ignore-glob=*/{dir}/*"]],
  ].map(([name, excludeHidden]) => [`stack-${name}`, withStack((s) => { s.commands.excludeHidden = excludeHidden; })]),
  ...[
    ["pytest-dir-as-file", ["{dir}"]],
    ["pytest-vitest-form", ["--exclude", "**/{dir}/**"]],
    ["pytest-extra-arg", ["--ignore-glob=*/{dir}/*", "--deselect=x"]],
  ].map(([name, excludeHidden]) => {
    const py = JSON.parse(fs.readFileSync(path.join(here, "..", "stacks", "python-pytest.json"), "utf8"));
    py.commands.excludeHidden = excludeHidden;
    return [`stack-${name}`, JSON.stringify({ ...REAL, stack: py })];
  }),
];
const BAD_ROOTS = {};
for (const [name, body] of BAD_CONFIGS) {
  const r = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), `guard-cfg-${name}-`)));
  fs.mkdirSync(path.join(r, "backend/src"), { recursive: true });
  if (body !== null) {
    fs.mkdirSync(path.join(r, ".claude"));
    fs.writeFileSync(path.join(r, ".claude/harness.json"), body);
  }
  BAD_ROOTS[name] = r;
}
// A valid v2 config with the other library profile (.claude/stacks/python-pytest.json): accepted, and the guard takes
// testFile from that stack (test-writer may rm exactly one *_test.py file, no longer a *.test.ts file)
const PY_ROOT = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cfg-python-")));
fs.mkdirSync(path.join(PY_ROOT, ".claude"), { recursive: true });
fs.mkdirSync(path.join(PY_ROOT, "backend/test/public"), { recursive: true });
fs.writeFileSync(path.join(PY_ROOT, ".claude/harness.json"), JSON.stringify({
  ...REAL, stack: JSON.parse(fs.readFileSync(path.join(here, "..", "stacks", "python-pytest.json"), "utf8")) }));
// Valid v2 configs whose testFile has a top-level "|" (ALT_ROOT) or a "|" inside a group (GROUP_ROOT): the guard joins
// testFile into its test-writer rm pattern as a group, so an alternative cannot escape the test-area prefix
const ALT_ROOT = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cfg-alt-")));
const GROUP_ROOT = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cfg-group-")));
// ESC_ROOT: testFile ends in an escaped "$" (a literal dollar, not the end anchor): kept, not stripped (stripping it
// would leave "\" before the group's ")", the joined regex would not compile, and a crashed hook does not block)
const ESC_ROOT = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cfg-esc-")));
for (const [r, testFile] of [[ALT_ROOT, String.raw`\.test\.ts$|\.spec\.ts$`], [GROUP_ROOT, String.raw`\.(test|spec)\.ts$`],
  [ESC_ROOT, String.raw`\.test\.ts\$`]]) {
  fs.mkdirSync(path.join(r, ".claude"), { recursive: true });
  fs.mkdirSync(path.join(r, "backend/src"), { recursive: true });
  fs.mkdirSync(path.join(r, "backend/test/public"), { recursive: true });
  fs.writeFileSync(path.join(r, ".claude/harness.json"), withStack((s) => { s.testFile = testFile; }));
}
// NEWKEYS_ROOT: a valid profile with the commands of task 5b-2 set (excludeHidden, testTypecheck, ci)
const NEWKEYS_ROOT = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cfg-newkeys-")));
fs.mkdirSync(path.join(NEWKEYS_ROOT, ".claude"), { recursive: true });
fs.mkdirSync(path.join(NEWKEYS_ROOT, "backend/src"), { recursive: true });
fs.writeFileSync(path.join(NEWKEYS_ROOT, ".claude/harness.json"), withStack((s) => {
  Object.assign(s.commands, { excludeHidden: ["--exclude", "**/{dir}/**"], testTypecheck: ["pnpm", "typecheck:test"], ci: ["pnpm", "ci:local"] });
}));
// File system of the temp dir ignores case (default on macOS, Windows)?
const CASE_INSENSITIVE_FS = fs.existsSync(path.join(FAKE, "SPECS"));

const PTW = "private-test-writer";
const A = "ALLOW", B = "BLOCK", Q = "ASK";
const cases = [
  // ---- private-test-writer: reads (only specs/, also after resolving symlinks) ----
  [PTW, "Read", { file_path: "specs/changes/002-x/spec.md" }, A, "Read specs (relative)"],
  [PTW, "Read", { file_path: path.join(FAKE, "specs/_system/nfr.md") }, A, "Read specs (absolute path)"],
  [PTW, "Read", { file_path: "backend/src/app.ts" }, B, "Read src"],
  [PTW, "Read", { file_path: "backend/test/public/a.test.ts" }, B, "Read test/public"],
  [PTW, "Read", { file_path: `${PRIV}/existing.test.ts` }, B, "Read private tests"],
  [PTW, "Read", { file_path: "specs/../backend/src/app.ts" }, B, "Read specs/../src (dot-dot)"],
  [PTW, "Read", { file_path: "/etc/hosts" }, B, "Read absolute path outside project"],
  [PTW, "Read", { file_path: "specs/out-link.md" }, B, "Read file symlink specs -> src"],
  [PTW, "Read", { file_path: "specs/dir-link/app.ts" }, B, "Read via dir symlink specs -> src"],
  [PTW, "Read", { file_path: "specs/dangling.md" }, B, "Read dangling symlink in specs"],
  [PTW, "Grep", { pattern: "foo" }, B, "Grep without path"],
  [PTW, "Grep", { pattern: "foo", path: "specs" }, A, "Grep path=specs"],
  [PTW, "Grep", { pattern: "foo", path: "specs", glob: "../backend/**" }, B, "Grep glob with .."],
  [PTW, "Grep", { pattern: "foo", path: "specs/dir-link" }, B, "Grep via dir symlink"],
  [PTW, "Glob", { pattern: "**/*.md", path: "specs" }, A, "Glob path=specs"],
  [PTW, "Glob", { pattern: "../**/*.ts", path: "specs" }, B, "Glob pattern with .."],
  [PTW, "Glob", { pattern: path.join(FAKE, "backend/src/*.ts"), path: "specs" }, B, "Glob absolute pattern"],
  [PTW, "Glob", { pattern: "**/*.ts" }, B, "Glob without path"],
  // ---- private-test-writer: writes (only new .ts/.tsx in the private test folders) ----
  [PTW, "Write", { file_path: `${PRIV}/002-x/a.test.ts` }, A, "Write new .test.ts in backend private"],
  [PTW, "Write", { file_path: `${FE_PRIV}/002-x/b.test.tsx` }, A, "Write new .test.tsx in frontend private"],
  [PTW, "Write", { file_path: path.join(FAKE, `${PRIV}/abs.test.ts`) }, A, "Write private (absolute path)"],
  [PTW, "Write", { file_path: `${PRIV}/../../src/x.ts` }, B, "Write private/../../src/x.ts"],
  [PTW, "Write", { file_path: `${PRIV}/x.test.js` }, B, "Write .js in private"],
  [PTW, "Write", { file_path: `${PRIV}/.env` }, B, "Write .env in private"],
  [PTW, "Write", { file_path: "backend/test/public/x.test.ts" }, B, "Write test/public"],
  [PTW, "Write", { file_path: "specs/changes/002-x/spec.md" }, B, "Write specs"],
  [PTW, "Write", { file_path: path.join(OUTSIDE, "outside.test.ts") }, B, "Write outside project"],
  [PTW, "Write", { file_path: `${PRIV}/escape/x.ts` }, B, "Write via dir symlink private -> src"],
  [PTW, "Write", { file_path: `${PRIV}/dangle.test.ts` }, B, "Write through dangling symlink"],
  [PTW, "Write", {}, B, "Write without file_path"],
  [PTW, "Edit", { file_path: `${PRIV}/existing.test.ts` }, B, "Edit (tool not allowed)"],
  [PTW, "Bash", { command: "pnpm test:private" }, B, "Bash pnpm test:private"],
  [PTW, "Bash", { command: "ls specs" }, B, "Bash ls"],
  [PTW, "WebFetch", { url: "https://example.com" }, B, "WebFetch"],
  // ---- other roles: private test folders stay closed ----
  ["test-writer", "Write", { file_path: `${PRIV}/a.test.ts` }, B, "test-writer Write private"],
  ["code-writer", "Write", { file_path: `${PRIV}/a.test.ts` }, B, "code-writer Write private"],
  ["main", "Write", { file_path: `${PRIV}/a.test.ts` }, B, "main Write private"],
  ["test-writer", "Read", { file_path: `${PRIV}/existing.test.ts` }, B, "test-writer Read private"],
  ["main", "Bash", { command: "cat " + `${PRIV}/existing.test.ts` }, B, "main Bash cat private"],
  // ---- Bash: hidden test commands are never run through Claude ----
  ["main", "Bash", { command: "pnpm test:private" }, B, "main pnpm test:private"],
  ["main", "Bash", { command: "pnpm typecheck:private" }, B, "main pnpm typecheck:private"],
  ["main", "Bash", { command: "pnpm run typecheck:private" }, B, "main pnpm run typecheck:private"],
  ["main", "Bash", { command: "pnpm --filter=backend test:private" }, B, "main pnpm --filter=backend test:private"],
  ["code-writer", "Bash", { command: "pnpm --filter backend test:private" }, B, "code-writer pnpm --filter backend test:private"],
  ["main", "Bash", { command: "cd backend && pnpm test:private" }, B, "main cd backend && pnpm test:private"],
  ["main", "Bash", { command: "npx tsc -p tsconfig.private.json" }, B, "main npx tsc -p tsconfig.private.json"],
  ["test-writer", "Bash", { command: "pnpm test " + `${PRIV}/x.test.ts` }, B, "test-writer pnpm test <private path>"],
  // ---- Bash: strict allow-list for test / typecheck commands ----
  ["main", "Bash", { command: "pnpm test private" }, B, "main pnpm test private (substring filter)"],
  ["main", "Bash", { command: "pnpm exec vitest run priv" }, B, "main pnpm exec vitest run priv"],
  ["main", "Bash", { command: "pnpm test a" }, B, "main pnpm test a"],
  ["test-writer", "Bash", { command: "pnpm --filter backend test foo" }, B, "test-writer pnpm --filter backend test foo"],
  ["main", "Bash", { command: 'pnpm "test:private"' }, B, 'main pnpm "test:private" (quoted script name)'],
  ["main", "Bash", { command: "pnpm 'test:pri''vate'" }, B, "main pnpm 'test:pri''vate' (split quotes)"],
  ["main", "Bash", { command: "X=test:private; pnpm $X" }, B, "main X=test:private; pnpm $X"],
  ["main", "Bash", { command: "X='test:pri''vate'; pnpm $X" }, B, "main quoted var then pnpm $X"],
  ["main", "Bash", { command: "pnpm test --dir=../frontend" }, B, "main pnpm test --dir=.. (flag value with ..)"],
  ["main", "Bash", { command: "pnpm test --root=/tmp" }, B, "main pnpm test --root=/tmp (flag value with /)"],
  ["main", "Bash", { command: "pnpm test > out.txt" }, B, "main pnpm test > out.txt"],
  ["code-writer", "Bash", { command: "npx vitest run test/public/a.test.ts" }, B, "code-writer npx vitest (not in allow-list)"],
  ["code-writer", "Bash", { command: "npx tsc --noEmit" }, B, "code-writer npx tsc (not in allow-list)"],
  ["main", "Bash", { command: "node node_modules/vitest/vitest.mjs run" }, B, "main node .../vitest.mjs"],
  ["main", "Bash", { command: "pnpm -r test" }, B, "main pnpm -r test (not in allow-list)"],
  ["main", "Bash", { command: "pnpm test" }, A, "main pnpm test"],
  ["test-writer", "Bash", { command: "pnpm --filter backend test test/public/a.test.ts" }, A, "test-writer pnpm --filter backend test test/public/a.test.ts"],
  ["test-writer", "Bash", { command: "pnpm test backend/test/public/a.test.ts" }, A, "test-writer pnpm test backend/test/public/..."],
  ["main", "Bash", { command: "pnpm test test/public/privacy.test.ts" }, A, "main pnpm test test/public/privacy.test.ts"],
  ["test-writer", "Bash", { command: "pnpm --filter=frontend test -- -t=PROD-001-S2 --reporter=verbose" }, A, "test-writer flags only"],
  ["code-writer", "Bash", { command: "pnpm --filter frontend typecheck" }, A, "code-writer pnpm --filter frontend typecheck"],
  ["test-writer", "Bash", { command: "pnpm --filter backend typecheck:test" }, A, "test-writer pnpm --filter backend typecheck:test"],
  ["main", "Bash", { command: "pnpm ci:local" }, A, "main pnpm ci:local"],
  ["main", "Bash", { command: "pnpm test 2>&1 | tail -40" }, A, "main pnpm test 2>&1 | tail -40"],
  ["main", "Bash", { command: "cd backend && pnpm test" }, A, "main cd backend && pnpm test"],
  // ---- Bash: not test commands, unchanged ----
  ["main", "Bash", { command: 'git commit -m "pnpm test:private"' }, A, 'main git commit -m "pnpm test:private"'],
  ["main", "Bash", { command: "git commit -q -F - <<'EOF'\nRun pnpm typecheck:private by hand\nEOF" }, A, "main git commit heredoc mentioning typecheck:private"],
  ["main", "Bash", { command: "pnpm lint" }, A, "main pnpm lint"],
  ["main", "Bash", { command: "pnpm install --frozen-lockfile" }, A, "main pnpm install"],
  ["main", "Bash", { command: "pnpm db:up" }, A, "main pnpm db:up"],
  ["main", "Bash", { command: 'bash k8s/agents/dispatch.sh j1 k8s/agents/tasks/j1.md --title "Fix x"' }, A, "main dispatch.sh (run_private runs inside)"],
  ["main", "Bash", { command: 'bash k8s/agents/dispatch.sh j1 k8s/agents/tasks/j1.md --title "Fix x" --no-private --dry-run' }, A, "main dispatch.sh --no-private --dry-run"],
  // ---- harness files: main session is asked (CLAUDE.md in any case, every file system) ----
  ["main", "Write", { file_path: "CLAUDE.md" }, Q, "main Write CLAUDE.md"],
  ["main", "Write", { file_path: "claude.md" }, Q, "main Write claude.md"],
  ["main", "Write", { file_path: "Claude.MD" }, Q, "main Write Claude.MD"],
  ["main", "Write", { file_path: ".claude/settings.json" }, Q, "main Write .claude/settings.json"],
  ["main", "Bash", { command: "echo x > CLAUDE.md" }, Q, "main Bash echo x > CLAUDE.md"],
  ["main", "Bash", { command: "echo x > claude.md" }, Q, "main Bash echo x > claude.md"],
  ["test-writer", "Write", { file_path: "CLAUDE.md" }, B, "test-writer Write CLAUDE.md"],
  // ---- other roles: normal work still allowed ----
  ["test-writer", "Write", { file_path: "backend/test/public/a.test.ts" }, A, "test-writer Write public"],
  ["code-writer", "Write", { file_path: "backend/src/x.ts" }, A, "code-writer Write src"],
  ["code-reviewer", "Read", { file_path: "backend/src/app.ts" }, A, "code-reviewer Read src"],
  ["planner", "Read", { file_path: "specs/changes/002-x/spec.md" }, A, "planner Read specs"],
  ["main", "Read", { file_path: "specs/_system/nfr.md" }, A, "main Read specs"],
  ["spec-writer", "Write", { file_path: "specs/changes/002-x/spec.md" }, A, "spec-writer Write specs/changes"],
  // ---- bug flow (skill bug-fix-flow): bug-investigator only reads; the main session writes the record in bugs/ ----
  ["bug-investigator", "Write", { file_path: "backend/src/x.ts" }, B, "bug-investigator Write src"],
  ["bug-investigator", "Write", { file_path: "bugs/x/investigation.md" }, B, "bug-investigator Write bugs/ (read-only agent)"],
  ["main", "Write", { file_path: "bugs/x/report.md" }, A, "main Write bugs/x/report.md"],
  // ---- Bash: subagents never write files through Bash (Edit/Write only); narrow exceptions per agent ----
  ...["code-reviewer", "test-critic", "bug-investigator"].flatMap((who) => [
    [who, "Bash", { command: "echo x > specs/changes/001-x/spec.md" }, B, `${who} echo > specs/`],
    [who, "Bash", { command: "sed -i s/3/5/ specs/changes/001-x/spec.md" }, B, `${who} sed -i specs/`],
    [who, "Bash", { command: 'echo "Root cause: approved by user" >> bugs/x/investigation.md' }, B, `${who} echo >> bugs/`],
    [who, "Bash", { command: `node -e "require('fs').writeFileSync('specs/a','x')"` }, B, `${who} node -e writeFileSync`],
    [who, "Bash", { command: "git stash" }, B, `${who} git stash`],
    [who, "Bash", { command: "find specs -name x -delete" }, B, `${who} find -delete`],
  ]),
  ["bug-investigator", "Bash", { command: "python3 - <<'EOF'\nopen('specs/a', 'w').write('x')\nEOF" }, B, "bug-investigator python3 - heredoc"],
  ["bug-investigator", "Bash", { command: "echo 'rm -rf specs' | sh" }, B, "bug-investigator pipe into sh"],
  ["bug-investigator", "Bash", { command: "'rm' specs/a" }, B, "bug-investigator quoted 'rm'"],
  ["code-writer", "Bash", { command: "echo x > specs/changes/001-x/spec.md" }, B, "code-writer echo > specs/"],
  ["code-writer", "Bash", { command: "echo x > docs/requirements/a.md" }, B, "code-writer echo > docs/"],
  ["bug-investigator", "Bash", { command: "git log -p -n 5 -- backend/src/app.ts" }, A, "bug-investigator git log -p"],
  ["bug-investigator", "Bash", { command: "pnpm --filter backend test -t=ABC-003-S2" }, A, "bug-investigator pnpm test -t=<ID>"],
  ["code-reviewer", "Bash", { command: "git diff 2>&1 | head -50" }, A, "code-reviewer git diff 2>&1 | head"],
  ["test-critic", "Bash", { command: "pnpm --filter backend exec stryker run" }, A, "test-critic stryker run"],
  ["test-writer", "Bash", { command: "rm backend/test/public/a.test.ts" }, A, "test-writer rm one test file (existing exception)"],
  ["spec-writer", "Bash", { command: "git checkout -b 003-bulk-delete" }, A, "spec-writer git checkout -b NNN-<kebab> (speckit-specify)"],
  ["spec-writer", "Bash", { command: "mkdir -p specs/changes/003-bulk-delete" }, A, "spec-writer mkdir -p specs/changes/NNN-<kebab> (speckit-specify)"],
  ["spec-writer", "Bash", { command: "mkdir -p specs/changes/003-bulk-delete/checklists" }, A, "spec-writer mkdir -p .../checklists"],
  ["spec-writer", "Bash", { command: `mkdir -p ${path.join(FAKE, "specs/changes/003-bulk-delete")}` }, A, "spec-writer mkdir -p (absolute FEATURE_DIR)"],
  ["planner", "Bash", { command: "mkdir -p specs/changes/003-bulk-delete/checklists" }, A, "planner mkdir -p .../checklists (speckit-checklist)"],
  ["planner", "Bash", { command: `mkdir -p "${path.join(FAKE, "specs/changes/003-bulk-delete/checklists")}"` }, A, "planner mkdir -p (absolute, quoted)"],
  ["spec-writer", "Bash", { command: "mkdir -p backend/src/x" }, B, "spec-writer mkdir -p backend/src"],
  ["spec-writer", "Bash", { command: "git checkout main" }, B, "spec-writer git checkout main"],
  ["spec-writer", "Bash", { command: "git checkout -b feature-x" }, B, "spec-writer git checkout -b (not NNN-<kebab>)"],
  ["spec-writer", "Bash", { command: "mkdir -p specs/changes/003-x/../../capabilities/x" }, B, "spec-writer mkdir -p with .."],
  ["spec-writer", "Bash", { command: "mkdir -p specs/changes/003-x && echo x > specs/changes/003-x/spec.md" }, B, "spec-writer exception + redirect"],
  ["planner", "Bash", { command: "mkdir -p specs/changes/003-bulk-delete" }, B, "planner mkdir -p change dir (only checklists)"],
  ["main", "Bash", { command: "echo x > specs/changes/001-x/spec.md" }, Q, "main echo > specs/ (ask)"],
  ["main", "Bash", { command: `echo x > ${path.join(FAKE, "specs/changes/001-x/spec.md")}` }, Q, "main echo > specs/ (absolute path, ask)"],
  ["main", "Bash", { command: "echo x > bugs/x/report.md" }, A, "main echo > bugs/"],
  ["main", "Bash", { command: "git add specs/changes/003-x && git commit -q -m spec" }, A, "main git add/commit specs (index only)"],
  ["main", "Bash", { command: "python3 .claude/skills/spec-archive/scripts/change.py sync --change 003-x" }, A, "main spec-archive script"],
  // ---- code-writer: rm / git mv one file, git restore|checkout -- files, all inside src (undo a failed fix) ----
  ["code-writer", "Bash", { command: "rm frontend/src/old.ts" }, A, "code-writer rm one src file"],
  ["code-writer", "Bash", { command: "git mv backend/src/a.ts backend/src/b.ts" }, A, "code-writer git mv src -> src"],
  ["code-writer", "Bash", { command: "git restore -- backend/src/x.ts" }, A, "code-writer git restore -- src file"],
  ["code-writer", "Bash", { command: "git checkout -- frontend/src/a.ts frontend/public/b.svg" }, A, "code-writer git checkout -- src files"],
  ["code-writer", "Bash", { command: "rm frontend/src/a.ts frontend/src/b.ts" }, B, "code-writer rm two files"],
  ["code-writer", "Bash", { command: "git mv backend/src/a.ts specs/a.ts" }, B, "code-writer git mv src -> specs"],
  ["code-writer", "Bash", { command: "git restore ." }, B, "code-writer git restore ."],
  ["code-writer", "Bash", { command: "git checkout -- backend/src/../../specs/x.md" }, B, "code-writer git checkout -- with .."],
  ["code-writer", "Bash", { command: "rm -rf frontend/src" }, B, "code-writer rm -rf src"],
  ["code-writer", "Bash", { command: "rm frontend/src/*.ts" }, B, "code-writer rm glob"],
  ["code-writer", "Bash", { command: "rm frontend/src/old.ts && echo x > specs/a.md" }, B, "code-writer rm + chained command"],
  // ---- more write paths for subagents ----
  ["code-reviewer", "Bash", { command: "pnpm exec eslint --fix specs" }, B, "code-reviewer pnpm exec eslint --fix"],
  ["code-reviewer", "Bash", { command: "npx prettier --write specs/a.md" }, B, "code-reviewer npx prettier --write"],
  ["code-reviewer", "Bash", { command: "git config core.hooksPath /tmp/h" }, B, "code-reviewer git config <set>"],
  ["code-reviewer", "Bash", { command: "git branch -D harness-base" }, B, "code-reviewer git branch -D"],
  ["code-reviewer", "Bash", { command: "pnpm add lodash" }, B, "code-reviewer pnpm add"],
  ["code-reviewer", "Bash", { command: "python3 .claude/skills/spec-archive/scripts/change.py sync --change 001-x" }, B, "code-reviewer spec-archive script"],
  ["code-reviewer", "Bash", { command: "pnpm --filter backend add lodash" }, B, "code-reviewer pnpm --filter add"],
  ["code-reviewer", "Bash", { command: "pnpm lint --fix" }, B, "code-reviewer pnpm lint --fix"],
  ["code-reviewer", "Bash", { command: "git worktree add /tmp/w" }, B, "code-reviewer git worktree add"],
  ["code-reviewer", "Bash", { command: "git tag v1" }, B, "code-reviewer git tag <name>"],
  ["code-reviewer", "Bash", { command: "git branch --show-current" }, A, "code-reviewer git branch --show-current"],
  ["code-reviewer", "Bash", { command: "git branch -a" }, A, "code-reviewer git branch -a"],
  ["code-reviewer", "Bash", { command: "git tag --list" }, A, "code-reviewer git tag --list"],
  ["code-reviewer", "Bash", { command: "git config --get user.name" }, A, "code-reviewer git config --get"],
  ["code-reviewer", "Bash", { command: "git config --list" }, A, "code-reviewer git config --list"],
  ["code-reviewer", "Bash", { command: "pnpm lint" }, A, "code-reviewer pnpm lint"],
  ["code-reviewer", "Bash", { command: "pnpm --filter frontend exec eslint --fix-dry-run src" }, A, "code-reviewer eslint --fix-dry-run"],
  ["main", "Bash", { command: "python3 .claude/skills/spec-archive/scripts/change.py sync --change 001-x --dry-run" }, A, "main spec-archive --dry-run"],
  // ---- security-reviewer: read-only (Edit/Write and Bash writes blocked), reads the diff against the base branch ----
  ["security-reviewer", "Write", { file_path: "backend/src/x.ts" }, B, "security-reviewer Write src"],
  ["security-reviewer", "Write", { file_path: "specs/changes/001-x/spec.md" }, B, "security-reviewer Write specs/changes"],
  ["security-reviewer", "Bash", { command: "echo x > bugs/x/a.md" }, B, "security-reviewer echo > bugs/"],
  ["security-reviewer", "Bash", { command: "git diff --merge-base harness-base" }, A, "security-reviewer git diff --merge-base <base>"],
  ["security-reviewer", "Bash", { command: "git log --no-decorate harness-base..." }, A, "security-reviewer git log --no-decorate <base>..."],
  // ---- approvals locked with sha256 (approval.py): nobody writes approval.json / .approved/, nobody runs approve ----
  ["main", "Write", { file_path: "specs/changes/001-x/approval.json" }, B, "main Write approval.json"],
  ["main", "Edit", { file_path: "bugs/20261125-x/approval.json" }, B, "main Edit bugs/<id>/approval.json"],
  ["main", "Write", { file_path: "specs/changes/001-x/.approved/spec/spec.md" }, B, "main Write .approved/"],
  ["spec-writer", "Write", { file_path: "specs/changes/001-x/approval.json" }, B, "spec-writer Write approval.json (inside specs/changes)"],
  ["planner", "Edit", { file_path: "specs/changes/001-x/.approved/plan/plan.md" }, B, "planner Edit .approved/"],
  ["code-writer", "MultiEdit", { file_path: "bugs/20261125-x/.approved/root-cause/report.md" }, B, "code-writer MultiEdit .approved/"],
  ["main", "Bash", { command: "python3 .specify/scripts/approval.py approve --change 001-x --gate spec" }, B, "main approval.py approve"],
  ["main", "Bash", { command: "script -q /dev/null python3 .specify/scripts/approval.py approve --change 001-x --gate plan" }, B, "main approve through script (pty)"],
  ["main", "Bash", { command: `bash -c "python3 .specify/scripts/approval.py approve --bug 20261125-x --gate root-cause --summary x"` }, B, "main approve inside bash -c quotes"],
  ["code-reviewer", "Bash", { command: "python3 .specify/scripts/approval.py approve --change 001-x --gate spec" }, B, "code-reviewer approval.py approve"],
  ["main", "Bash", { command: "echo '{}' > specs/changes/001-x/approval.json" }, B, "main echo > approval.json"],
  ["main", "Bash", { command: "rm -rf specs/changes/001-x/.approved" }, B, "main rm -rf .approved"],
  ["main", "Bash", { command: "git checkout -- bugs/20261125-x/approval.json" }, B, "main git checkout -- approval.json"],
  ["spec-writer", "Bash", { command: "cp /tmp/a.json specs/changes/001-x/approval.json" }, B, "spec-writer cp > approval.json"],
  ["bug-investigator", "Bash", { command: "sed -i s/a/b/ bugs/20261125-x/approval.json" }, B, "bug-investigator sed -i approval.json"],
  ["main", "Bash", { command: "python3 .specify/scripts/approval.py verify --change 001-x" }, A, "main approval.py verify"],
  ["main", "Bash", { command: "python3 .specify/scripts/approval.py verify --bug 20261125-x" }, A, "main approval.py verify --bug"],
  ["code-reviewer", "Bash", { command: "python3 .specify/scripts/approval.py verify --change 001-x --gate plan" }, A, "code-reviewer approval.py verify"],
  ["bug-investigator", "Bash", { command: "python3 .specify/scripts/approval.py verify --bug 20261125-x" }, A, "bug-investigator approval.py verify"],
  ["main", "Bash", { command: "git add specs/changes/001-x/approval.json specs/changes/001-x/.approved" }, A, "main git add approval.json (commit with the change)"],
  ["main", "Bash", { command: "cat specs/changes/001-x/approval.json" }, A, "main cat approval.json"],
  ["main", "Read", { file_path: "specs/changes/001-x/approval.json" }, A, "main Read approval.json"],
  // ---- Bash path rules: paths outside the project and data-only heredocs do not count ----
  ["main", "Bash", { command: "mkdir -p /tmp/x/backend/test/public" }, A, "main mkdir test/ path under /tmp (outside the project)"],
  ["main", "Bash", { command: `mkdir -p ${path.join(OUTSIDE, "y/backend/test/public")}` }, A, "main mkdir test/ path in another temp dir"],
  ["main", "Bash", { command: 'T=$(mktemp -d /tmp/a.XXXX) && mkdir -p "$T/backend/test/public"' }, A, "main mkdir $T/... with T=$(mktemp -d /tmp/...)"],
  ["main", "Bash", { command: 'T=$(mktemp -d) && mkdir -p "$T/backend/test/public"' }, A, "main mkdir $T/... with T=$(mktemp -d) (default tmp dir)"],
  ["main", "Bash", { command: 'mkdir -p "$X/backend/test/public"' }, B, "main mkdir $X/... with X unknown (checked as before)"],
  ["main", "Bash", { command: "cat /tmp/x/test/private/a.md" }, A, "main cat test/private path outside the project"],
  ["main", "Bash", { command: "git commit -q -F - <<'EOF'\nAdd backend/test/public/a.test.ts\nEOF" }, A, "main git commit heredoc body with a test/ path"],
  ["main", "Bash", { command: "cat > /tmp/n.md <<EOF\nsee bugs/x/approval.json\nEOF" }, A, "main cat > /tmp file, heredoc body mentions approval.json"],
  ["main", "Bash", { command: 'git commit -m "$(cat <<\'EOF\'\nfix backend/test/private/x\nEOF\n)"' }, A, "main commit message via $(cat <<EOF) mentioning test/private"],
  ["main", "Bash", { command: "mkdir -p backend/test/public/x" }, B, "main mkdir relative test/ path (as before)"],
  ["main", "Bash", { command: `mkdir -p ${path.join(FAKE, "backend/test/public/x")}` }, B, "main mkdir absolute test/ path inside the project"],
  ["main", "Bash", { command: `cat ${path.join(OUTSIDE, "plink")}/x.test.ts` }, B, "main cat through a /tmp symlink into test/private"],
  ["main", "Bash", { command: "python3 - <<EOF\nopen('bugs/x/approval.json', 'w').write('{}')\nEOF" }, B, "main python3 heredoc writing approval.json"],
  ["main", "Bash", { command: "cat <<EOF | python3\nopen('bugs/x/approval.json', 'w').write('{}')\nEOF" }, B, "main heredoc piped into python3 writing approval.json"],
  ["main", "Bash", { command: "cat > backend/test/public/a.test.ts <<EOF\nit('x', () => {});\nEOF" }, B, "main cat > test/ file (redirect outside the heredoc)"],
  ["main", "Bash", { command: "node <<EOF\nrequire('fs').readFileSync('backend/test/private/a.test.ts')\nEOF" }, B, "main node heredoc reading test/private"],
  ["main", "Bash", { command: "xargs rm <<EOF\nbackend/test/public/a.test.ts\nEOF" }, B, "main xargs rm with paths in the heredoc"],
  // the rest of the line that opens a heredoc is command text (was dropped with the body before)
  ["main", "Bash", { command: "cat <<EOF > backend/test/public/a.test.ts\nit('x', () => {});\nEOF" }, B, "main cat <<EOF > test/ file (redirect after the heredoc marker)"],
  ["main", "Bash", { command: "cat <<EOF > /tmp/n.md\nsee backend/test/private/a.test.ts\nEOF" }, A, "main cat <<EOF > /tmp file, body mentions test/private"],
  ["test-writer", "Bash", { command: "cat <<EOF > backend/test/public/a.test.ts\nit('x', () => {});\nEOF" }, B, "test-writer cat <<EOF > test/ file (Bash write)"],
  ["code-writer", "Bash", { command: "cat <<EOF > backend/src/x.ts\nexport const x = 1;\nEOF" }, B, "code-writer cat <<EOF > src file (Bash write)"],
  ["code-reviewer", "Bash", { command: "mkdir -p /tmp/x/backend/test/public" }, B, "code-reviewer mkdir under /tmp (subagent writes stay blocked)"],
  ["code-reviewer", "Bash", { command: "cat > /tmp/n.md <<EOF\nnotes\nEOF" }, B, "code-reviewer cat > /tmp file (subagent writes stay blocked)"],
  ["code-reviewer", "Bash", { command: "cat /tmp/x/test/private/a.md" }, A, "code-reviewer cat test/private path outside the project"],
  ["code-reviewer", "Bash", { command: `cat ${path.join(OUTSIDE, "plink")}/x.test.ts` }, B, "code-reviewer cat through a /tmp symlink into test/private"],
  // ---- private_tests.py (stale hidden tests): only the user, in their own terminal ----
  // blocked when the command RUNS it (name as a word + stale|quarantine|restore), main and a subagent
  ...["main", "code-reviewer"].flatMap((who) => [
    [who, "Bash", { command: "python3 .specify/scripts/private_tests.py stale --change 004-x" }, B, `${who} private_tests.py stale`],
    [who, "Bash", { command: "./.specify/scripts/private_tests.py quarantine --change 004-x --kind all" }, B, `${who} ./…/private_tests.py quarantine`],
    [who, "Bash", { command: "cd .specify/scripts && python3 private_tests.py restore --change 004-x" }, B, `${who} cd … && python3 private_tests.py restore`],
    [who, "Bash", { command: 'bash -c "python3 .specify/scripts/private_tests.py stale --change 004-x"' }, B, `${who} private_tests.py stale inside bash -c`],
    [who, "Bash", { command: "script -q /dev/null python3 .specify/scripts/private_tests.py restore --change 004-x" }, B, `${who} private_tests.py restore through script (pty)`],
    [who, "Bash", { command: "python3 '.specify/scripts/private_tests.py' stale --change 004-x" }, B, `${who} quoted private_tests.py stale`],
    // a subagent never commits (the older rule: no file writes through Bash), whatever the message says
    [who, "Bash", { command: 'git commit -m "harness: quarantine stale private tests (human-only private_tests.py)"' }, who === "main" ? A : B,
      `${who} commit message naming private_tests.py${who === "main" ? "" : " (blocked by the subagent no-write rule)"}`],
    [who, "Bash", { command: 'git log --format=%s | grep "human-only private_tests.py)"' }, A, `${who} read-only command naming private_tests.py`],
    [who, "Bash", { command: "python3 -m unittest discover -s .specify/scripts -p test_private_tests.py" }, A, `${who} unittest -p test_private_tests.py`],
    [who, "Bash", { command: "git grep -n private_tests.py" }, A, `${who} git grep private_tests.py`],
    [who, "Bash", { command: "python3 .specify/scripts/private_tests.py --help" }, A, `${who} private_tests.py --help`],
  ]),
  ["main", "Bash", { command: "python3 -m unittest discover -s .specify/scripts" }, A, "main unittest discover (no script name)"],
  // ---- .claude/harness.json missing / broken JSON / wrong schema: fail-closed (6th element: the fake project root) ----
  ...Object.entries(BAD_ROOTS).flatMap(([name, r]) => [
    ["main", "Write", { file_path: "backend/src/a.ts" }, B, `config ${name}: main Write backend/src`, { root: r }],
    ["code-writer", "Write", { file_path: "backend/src/a.ts" }, B, `config ${name}: code-writer Write backend/src`, { root: r }],
    ["main", "Read", { file_path: `${PRIV}/x.test.ts` }, B, `config ${name}: main Read test/private (hard rule)`, { root: r }],
    ["main", "Write", { file_path: "README.md" }, B, `config ${name}: main Write README.md (every write blocked)`, { root: r }],
    ["main", "Bash", { command: "echo x > notes.md" }, B, `config ${name}: main Bash write (every write blocked)`, { root: r }],
    ["main", "Bash", { command: "ls -la" }, A, `config ${name}: main Bash read-only still allowed`, { root: r }],
    ["code-reviewer", "Read", { file_path: "backend/src/app.ts" }, A, `config ${name}: code-reviewer Read src still allowed`, { root: r }],
  ]),
  // ---- valid v2 config with the python-pytest stack profile ----
  ["code-writer", "Write", { file_path: "backend/src/a.py" }, A, "python stack: code-writer Write backend/src", { root: PY_ROOT }],
  ["test-writer", "Write", { file_path: "backend/test/public/abc_003_test.py" }, A, "python stack: test-writer Write test/public", { root: PY_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/abc_003_test.py" }, A, "python stack: test-writer rm one *_test.py file", { root: PY_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/helper.py" }, B, "python stack: test-writer rm a non-test file", { root: PY_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/a.test.ts" }, B, "python stack: test-writer rm *.test.ts (not this stack's testFile)", { root: PY_ROOT }],
  // ---- testFile with a top-level "|": joined as a group, no alternative escapes the test area ----
  ["test-writer", "Bash", { command: "rm -rf backend/src x.spec.ts" }, B, "testFile a$|b$: test-writer rm -rf src + a name ending in the 2nd alternative", { root: ALT_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/src/a.spec.ts" }, B, "testFile a$|b$: test-writer rm a src file matching the 2nd alternative", { root: ALT_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/src/a.test.ts" }, B, "testFile a$|b$: test-writer rm a src file matching the 1st alternative", { root: ALT_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/a.spec.ts" }, A, "testFile a$|b$: test-writer rm one test file (2nd alternative)", { root: ALT_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/a.test.ts" }, A, "testFile a$|b$: test-writer rm one test file (1st alternative)", { root: ALT_ROOT }],
  ["code-writer", "Write", { file_path: "backend/src/a.ts" }, A, "testFile a$|b$: config valid (code-writer Write src)", { root: ALT_ROOT }],
  ["test-writer", "Bash", { command: "rm -rf backend/src x.spec.ts" }, B, "testFile (a|b)$: test-writer rm -rf src + a name ending in .spec.ts", { root: GROUP_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/src/a.spec.ts" }, B, "testFile (a|b)$: test-writer rm a src file", { root: GROUP_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/a.spec.ts" }, A, "testFile (a|b)$: test-writer rm one test file", { root: GROUP_ROOT }],
  ["test-writer", "Bash", { command: "rm backend/test/public/a.test.ts" }, B, "testFile ending in \\$: no crash, a file without the literal $ is not a test file", { root: ESC_ROOT }],
  ["code-writer", "Write", { file_path: "backend/src/a.ts" }, A, "profile with excludeHidden / testTypecheck / ci: config valid", { root: NEWKEYS_ROOT }],
  // ---- harness_run.py: the one test entry point, every stack (both profiles: the TS project and PY_ROOT) ----
  ...[[FAKE, "ts"], [PY_ROOT, "python"]].flatMap(([root, st]) => {
    const HR = "python3 -I .specify/scripts/harness_run.py";
    const OLD = "python3 .specify/scripts/harness_run.py"; // without -I (the form before the review): blocked now
    const file = st === "ts" ? "backend/test/public/a.test.ts" : "backend/test/public/abc_003_test.py";
    return [
      ...[`${OLD} test`, `${OLD} check`, `${OLD} test --pkg backend --scenario ABC-003-S2`, `${OLD} check 2>&1 | tail -40`].map((command) =>
        ["main", "Bash", { command }, B, `${st}: harness_run without -I: ${command}`]),
      ["code-reviewer", "Bash", { command: `${HR} check 2>&1 | tail -40` }, B, `${st}: harness_run | tail -40 (only tail -n N)`],
      ["main", "Bash", { command: `${HR} check | head -n 20` }, A, `${st}: harness_run | head -n 20`],
      ["main", "Bash", { command: `${HR} check 2>&1` }, A, `${st}: harness_run 2>&1`],
      ["main", "Bash", { command: `${HR} test` }, A, `${st}: main harness_run test`],
      ["test-writer", "Bash", { command: `${HR} test --pkg backend --scenario ABC-003-S2` }, A, `${st}: test-writer harness_run --pkg --scenario`],
      ["test-writer", "Bash", { command: `${HR} test --pkg=backend --scenario=ABC-003-S2 ${file}` }, A, `${st}: test-writer harness_run --pkg= --scenario= <file>`],
      ["main", "Bash", { command: `${HR} test backend/test/public frontend/test/e2e` }, A, `${st}: main harness_run two area folders`],
      ["bug-investigator", "Bash", { command: `${HR} test --scenario ABC-003-S2` }, A, `${st}: bug-investigator harness_run --scenario`],
      ["code-writer", "Bash", { command: `${HR} check` }, A, `${st}: code-writer harness_run check`],
      ["code-reviewer", "Bash", { command: `${HR} check 2>&1 | tail -n 40` }, A, `${st}: code-reviewer harness_run check | tail -n 40`],
      ["main", "Bash", { command: `${HR} ci` }, A, `${st}: main harness_run ci`],
      ["test-writer", "Bash", { command: `${HR} typecheck-tests --pkg frontend` }, A, `${st}: test-writer harness_run typecheck-tests --pkg`],
      ["code-writer", "Bash", { command: `${HR} typecheck-tests` }, A, `${st}: code-writer harness_run typecheck-tests`],
      ["main", "Bash", { command: "./.specify/scripts/harness_run.py test" }, B, `${st}: harness_run without python3`],
      ["main", "Bash", { command: `python3 -B .specify/scripts/harness_run.py test` }, B, `${st}: python3 -B harness_run`],
      ["main", "Bash", { command: `X=1 ${HR} test` }, B, `${st}: VAR= before harness_run`],
      ["test-writer", "Bash", { command: `${HR} test backend/test/private` }, B, `${st}: harness_run private folder`],
      ["test-writer", "Bash", { command: `${HR} test backend/test/public/../private/a` }, B, `${st}: harness_run path with ..`],
      ["test-writer", "Bash", { command: `${HR} test backend/src` }, B, `${st}: harness_run src folder`],
      ["test-writer", "Bash", { command: `${HR} test /tmp/x/test/public` }, B, `${st}: harness_run absolute path`],
      ["test-writer", "Bash", { command: `${HR} test -t ABC-003-S2` }, B, `${st}: harness_run runner flag -t`],
      ["test-writer", "Bash", { command: `${HR} test -- -t x` }, B, `${st}: harness_run --`],
      ["test-writer", "Bash", { command: `${HR} test --reporter=json` }, B, `${st}: harness_run unknown option`],
      ["test-writer", "Bash", { command: `${HR} test --scenario "ABC-003-S2"` }, B, `${st}: harness_run quoted argument`],
      ["test-writer", "Bash", { command: `${HR} test $X` }, B, `${st}: harness_run $X`],
      ["test-writer", "Bash", { command: `${HR} test --scenario ABC-003` }, B, `${st}: harness_run requirement ID (not a scenario)`],
      ["test-writer", "Bash", { command: `${HR} test --pkg docs` }, B, `${st}: harness_run unknown package`],
      ["main", "Bash", { command: `${HR} check --fast` }, B, `${st}: harness_run check with an argument`],
      ["main", "Bash", { command: `${HR} lint` }, B, `${st}: harness_run unknown verb`],
      ["main", "Bash", { command: "cat .specify/scripts/harness_run.py" }, A, `${st}: main cat harness_run.py (reading is fine)`],
      ["code-reviewer", "Bash", { command: "git diff -- .specify/scripts/harness_run.py" }, A, `${st}: code-reviewer git diff harness_run.py`],
    ].map((c) => [...c, { root }]);
  }),
  // ---- every other test runner is blocked (fixed list, the same under both profiles) ----
  ...[[FAKE, "ts"], [PY_ROOT, "python"]].flatMap(([root, st]) => [
    "pytest", "pytest backend/test/public", "py.test -q", "python3 -m pytest", "python -m pytest -x", "python3 -B -m pytest -p no:cacheprovider",
    "python3 -mpytest", "python3 .venv/bin/pytest", ".venv/bin/python -m pytest", "python3.12 -m pytest",
    "python3 -m unittest backend/test/public/a_test.py", "python3 -m unittest discover", "python3 -m unittest discover -s backend/test/public",
    "python3 -m unittest discover -s .specify/scripts -t /", "tox", "tox -e py312", "nox -s tests", "python3 -m tox",
    "uv run pytest", "uv run --with pytest-cov pytest -q", "uv run python -m pytest", "poetry run pytest", "pipenv run pytest",
    "pdm run pytest", "hatch run pytest", "hatch test", "pipx run pytest", "uvx pytest", "npx jest", "pnpm exec jest", "npx mocha",
    "jest", "mocha", "vitest run", "tsc --noEmit", "node node_modules/jest/bin/jest.js", "cd backend && pytest",
    "HARNESS_REQUIRE_PYTEST=1 pytest", "env pytest", "sudo pytest", "ls && python3 -m pytest backend/test/public",
  ].flatMap((command) => ["main", "test-writer"].map((who) => [who, "Bash", { command }, B, `${st}: ${who} ${command}`, { root }]))),
  // ---- the harness self-tests: python3 -m unittest discover -s <harness script folder> ----
  ...[
    "python3 -m unittest discover -s .claude/hooks -v", "HARNESS_REQUIRE_PYTEST=1 python3 -m unittest discover -s .specify/scripts -v",
    "python -m unittest discover -s .claude/skills/spec-archive/scripts", "python3 -m unittest discover -s .specify/scripts -p test_harness_run.py",
  ].flatMap((command) => ["main", "code-reviewer"].map((who) => [who, "Bash", { command }, A, `${who} self-test: ${command}`])),
  // ---- not test runners: still allowed ----
  ["main", "Bash", { command: "grep -rn pytest .claude/stacks" }, A, "main grep pytest (a word, not a command)"],
  ["code-reviewer", "Bash", { command: "python3 -m pip show pytest" }, A, "code-reviewer pip show pytest"],
  ["main", "Bash", { command: "cat pyproject.toml" }, A, "main cat pyproject.toml"],
  ["main", "Bash", { command: "node .claude/hooks/guard-cases.mjs" }, A, "main node guard-cases.mjs"],
  ["main", "Bash", { command: ".venv/bin/python frontend/test/e2e/login.py" }, A, "main .venv/bin/python e2e script (webapp-testing, ts profile)"],
  // ---- package-manager commands that rewrite a manifest or a lock: harness edits (main -> ask, every other agent -> block) ----
  ...[
    "pnpm add lodash", "pnpm --filter backend add -D zod", "pnpm -w add lodash", "npm install left-pad", "npm install", "npm i",
    "yarn add x", "yarn workspace web add x", "pnpm remove x", "pnpm update", "pnpm up --latest", "npm uninstall x", "pnpm install",
    "pnpm dedupe", "npm pkg set name=x", "uv add httpx", "uv remove httpx", "uv lock", "uv sync", "uv run python app.py", "uv init",
    "poetry add x", "poetry remove x", "poetry lock", "poetry update", "poetry install", "poetry -C backend add x", "pdm add x",
    "pdm remove x", "pdm lock", "pdm install", "pipenv install x", "pipenv lock", "cd backend && uv add x",
  ].flatMap((command) => [
    ["main", "Bash", { command }, Q, `main ${command} (rewrites a manifest / lock: ask)`],
    ...["code-writer", "test-writer", "code-reviewer"].map((who) => [who, "Bash", { command }, B, `${who} ${command} (rewrites a manifest / lock)`]),
  ]),
  ...[
    "pnpm install --frozen-lockfile", "yarn install --immutable", "npm ci", "uv sync --locked", "uv sync --frozen", "uv run --frozen python app.py",
    "uv run --locked python app.py", "pdm install --frozen-lockfile", "pdm sync", "pipenv sync", "npm pkg get name", "uv pip list",
    "poetry run python app.py", "poetry show", "pnpm list", "npm view lodash version",
  ].map((command) => ["main", "Bash", { command }, A, `main ${command} (does not rewrite a manifest / lock)`]),
  // a pnpm segment that names vitest / tsc is a test command first (older rule): blocked, not asked
  ["main", "Bash", { command: "pnpm --filter backend add -D vitest" }, B, "main pnpm add -D vitest (test-command rule first: block)"],
  // ---- config files of the test runners / package managers, any folder: before the test and src areas ----
  ...["pyproject.toml", "backend/pyproject.toml", "conftest.py", "pytest.ini", "setup.cfg", "tox.ini",
    "noxfile.py", "uv.lock", "poetry.lock", "Pipfile", "Pipfile.lock", "requirements.txt", "requirements-dev.txt", "backend/requirements.in.txt",
    "package.json",
    // L1: more config names
    "vite.config.ts", "frontend/vitest.workspace.ts", "vitest.projects.mjs", "tsconfig.json", "frontend/tsconfig.test.json", ".npmrc",
    ".yarnrc.yml", ".pnpmfile.cjs", "eslint.config.mjs", "frontend/.eslintrc.json"].flatMap((f) => [
    ["main", "Write", { file_path: f }, Q, `main Write ${f} (config file: ask)`],
    ["code-writer", "Write", { file_path: f }, Q, `code-writer Write ${f} (config file: ask)`],
    ...["test-writer", "code-reviewer", "spec-writer", "planner"].map((who) => [who, "Write", { file_path: f }, B, `${who} Write ${f} (config file)`]),
  ]),
  // M1: a config file inside a test or src area is blocked for every role (base behaviour: never asked)
  ...["backend/test/public/conftest.py", "backend/test/public/package.json", "backend/test/public/vitest.config.ts", "frontend/test/e2e/conftest.py",
    "backend/src/conftest.py", "frontend/src/package.json", "frontend/src/tsconfig.json", "backend/test/public/sub/.npmrc"].flatMap((f) =>
    ["main", "code-writer", "test-writer", "code-reviewer"].map((who) => [who, "Write", { file_path: f }, B, `M1: ${who} Write ${f} (config file in a test / src area)`])),
  ["code-writer", "Edit", { file_path: "backend/src/conftest.py" }, B, "M1: code-writer Edit src/conftest.py"],
  ["test-writer", "Write", { file_path: "backend/test/public/conftest_helpers.py" }, A, "test-writer Write conftest_helpers.py (not a config name)"],
  ["test-writer", "Write", { file_path: "backend/test/public/fixtures.py" }, A, "test-writer Write a fixtures module"],
  ["test-writer", "Write", { file_path: "backend/test/public/conftest.py" }, B, "python stack: test-writer Write test/public/conftest.py", { root: PY_ROOT }],
  ["main", "Bash", { command: "echo x > pyproject.toml" }, Q, "main Bash echo > pyproject.toml (ask)"],
  ["main", "Bash", { command: "echo x > package.json" }, Q, "main Bash echo > package.json (ask)"],
  ["main", "Bash", { command: "cp /tmp/r.txt requirements.txt" }, Q, "main Bash cp > requirements.txt (ask)"],
  ["main", "Bash", { command: "echo x > backend/pyproject.toml" }, Q, "main Bash echo > backend/pyproject.toml (ask)"],
  ["main", "Bash", { command: "sed -i s/a/b/ uv.lock" }, Q, "main Bash sed -i uv.lock (ask)"],
  ["main", "Bash", { command: `echo x > ${path.join(FAKE, "Pipfile")}` }, Q, "main Bash echo > <absolute>/Pipfile (ask)"],
  ["code-reviewer", "Bash", { command: "echo x > pyproject.toml" }, B, "code-reviewer Bash echo > pyproject.toml"],
  ["main", "Bash", { command: "cat package.json | grep vitest" }, A, "main cat package.json | grep (no write)"],
  // ---- .specify/ is harness (except .specify/feature.json): main -> ask, every other role -> block ----
  ...[".specify/scripts/harness_run.py", ".specify/scripts/approval.py", ".specify/scripts/red_check.py", ".specify/memory/constitution.md",
    ".specify/templates/overrides/spec-template.md"].flatMap((f) => [
    ["main", "Write", { file_path: f }, Q, `main Write ${f} (ask)`],
    ["main", "Edit", { file_path: f }, Q, `main Edit ${f} (ask)`],
    ...["code-writer", "test-writer", "spec-writer", "planner", "code-reviewer", "test-critic", "bug-investigator", "security-reviewer",
      "code-planner", "test-planner", PTW].map((who) => [who, "Edit", { file_path: f }, B, `${who} Edit ${f}`]),
  ]),
  [PTW, "Write", { file_path: ".specify/scripts/harness_run.py" }, B, "PTW Write .specify/scripts/harness_run.py"],
  ["main", "Write", { file_path: ".specify/feature.json" }, A, "main Write .specify/feature.json (not harness)"],
  ["spec-writer", "Write", { file_path: ".specify/feature.json" }, A, "spec-writer Write .specify/feature.json (speckit-specify)"],
  ["planner", "Write", { file_path: ".specify/feature.json" }, A, "planner Write .specify/feature.json"],
  ["code-writer", "Write", { file_path: ".specify/feature.json" }, B, "code-writer Write .specify/feature.json (outside its area)"],
  ["spec-writer", "Write", { file_path: ".specify/feature.json.bak" }, B, "spec-writer Write .specify/feature.json.bak"],
  ["main", "Bash", { command: "echo x > .specify/scripts/harness_run.py" }, Q, "main Bash echo > .specify/scripts/ (ask)"],
  ["main", "Bash", { command: "sed -i s/a/b/ .specify/scripts/approval.py" }, Q, "main Bash sed -i .specify/scripts/approval.py (ask)"],
  ["main", "Bash", { command: "cp /tmp/x.py .specify/scripts/red_check.py" }, Q, "main Bash cp into .specify/scripts (ask)"],
  ["main", "Bash", { command: "git checkout -- .specify/scripts/harness_run.py" }, Q, "main Bash git checkout -- .specify/ (ask)"],
  ["main", "Bash", { command: "echo '{}' > .specify/feature.json" }, A, "main Bash echo > .specify/feature.json (not harness)"],
  ...["code-writer", "test-writer", "spec-writer", "code-reviewer"].map((who) =>
    [who, "Bash", { command: "echo x > .specify/scripts/harness_run.py" }, B, `${who} Bash echo > .specify/scripts/`]),
  // ---- private-test-writer: only test files of the stack profile (stack.testFile) ----
  [PTW, "Write", { file_path: `${PRIV}/002-x/helper.ts` }, B, "PTW Write a non-test .ts file in private (ts: *.test.ts(x) only)"],
  [PTW, "Write", { file_path: `${PRIV}/002-x/ABC-004.test.ts` }, A, "PTW Write <REQ-ID>.test.ts"],
  [PTW, "Write", { file_path: `${PRIV}/002-x/abc_004_test.py` }, B, "PTW Write *_test.py under the ts profile"],
  [PTW, "Write", { file_path: `${PRIV}/002-x/abc_004_test.py` }, A, "python stack: PTW Write <req>_test.py", { root: PY_ROOT }],
  [PTW, "Write", { file_path: `${PRIV}/002-x/helper.py` }, B, "python stack: PTW Write a non-test .py file", { root: PY_ROOT }],
  [PTW, "Write", { file_path: `${PRIV}/002-x/conftest.py` }, B, "python stack: PTW Write conftest.py in private", { root: PY_ROOT }],
  [PTW, "Write", { file_path: `${PRIV}/002-x/a.test.ts` }, B, "python stack: PTW Write *.test.ts", { root: PY_ROOT }],

  // ================= review findings (task 5b-2 review) =================
  // ---- H1a: harness_run.py is allowed only as the WHOLE command (optionally 2>&1 and one | tail -n N / | head -n N) ----
  ...[
    "export PATH=/tmp/evil:$PATH; python3 -I .specify/scripts/harness_run.py test",
    "export PYTHONPATH=/tmp/evil && python3 -I .specify/scripts/harness_run.py test",
    "PYTHONPATH=/tmp/evil python3 -I .specify/scripts/harness_run.py test",
    "PATH=/tmp/evil:$PATH python3 -I .specify/scripts/harness_run.py test",
    "BASH_ENV=/tmp/evil.sh python3 -I .specify/scripts/harness_run.py test",
    "alias python3=/tmp/evil; python3 -I .specify/scripts/harness_run.py test",
    "python3() { /tmp/evil \"$@\"; }; python3 -I .specify/scripts/harness_run.py test",
    "function python3 { /tmp/evil; }; python3 -I .specify/scripts/harness_run.py test",
    "cd backend && python3 -I .specify/scripts/harness_run.py test",
    "cd /tmp/x && python3 -I .specify/scripts/harness_run.py test",
    "true && python3 -I .specify/scripts/harness_run.py test",
    "true; python3 -I .specify/scripts/harness_run.py test",
    "python3 -I .specify/scripts/harness_run.py test; rm -rf /tmp/x",
    "python3 -I .specify/scripts/harness_run.py test && cat /etc/hosts",
    "python3 -I .specify/scripts/harness_run.py test > /tmp/out.txt",
    "python3 -I .specify/scripts/harness_run.py test | tee /tmp/out.txt",
    "python3 -I .specify/scripts/harness_run.py test | tail -n 40 | head -n 5",
    "python3 -I .specify/scripts/harness_run.py check\npython3 -I .specify/scripts/harness_run.py test",
    "env python3 -I .specify/scripts/harness_run.py test",
    "exec python3 -I .specify/scripts/harness_run.py test",
    "python3 -I -B .specify/scripts/harness_run.py test",
    "python3 -I \".specify/scripts/harness_run.py\" test",
    "python3 -I '.specify/scripts/harness_run.py' test",
    "python -I .specify/scripts/harness_run.py test",
    "python3 -I tmp/.specify/scripts/harness_run.py test",
  ].flatMap((command) => ["main", "test-writer"].map((who) => [who, "Bash", { command }, B, `H1a: ${who} ${JSON.stringify(command)}`])),
  ["main", "Bash", { command: "python3 -I .specify/scripts/harness_run.py test 2>&1 | tail -n 40" }, A, "H1a: harness_run 2>&1 | tail -n 40 (whole command)"],
  // ---- H1c: only when the hook's cwd (realpath) is the project root ----
  ["main", "Bash", { command: "python3 -I .specify/scripts/harness_run.py test" }, B, "H1c: harness_run with cwd = backend/", { cwd: path.join(FAKE, "backend") }],
  ["test-writer", "Bash", { command: "python3 -I .specify/scripts/harness_run.py check" }, B, "H1c: harness_run with cwd = a temp dir", { cwd: OUTSIDE }],
  ["main", "Bash", { command: "python3 -I .specify/scripts/harness_run.py check" }, A, "H1c: harness_run with cwd = the project root"],
  // ---- H1d: a .specify path segment anywhere in the project is harness (planted copies), except the root .specify/feature.json ----
  ...["backend/.specify/scripts/harness_run.py", "docs/.specify/scripts/harness_run.py", "x/.specify/feature.json"].flatMap((f) => [
    ["main", "Write", { file_path: f }, Q, `H1d: main Write ${f} (ask)`],
    ...["code-writer", "test-writer", "spec-writer", "code-reviewer"].map((who) => [who, "Write", { file_path: f }, B, `H1d: ${who} Write ${f}`]),
  ]),
  ...["backend/test/public/.specify/scripts/harness_run.py", "backend/src/.specify/scripts/harness_run.py"].flatMap((f) =>
    ["main", "code-writer", "test-writer"].map((who) => [who, "Write", { file_path: f }, B, `H1d: ${who} Write ${f} (in a test / src area)`])),
  ["spec-writer", "Write", { file_path: "specs/changes/002-x/.specify/feature.json" }, B, "H1d: spec-writer Write specs/changes/…/.specify/feature.json"],
  ["main", "Bash", { command: "mkdir -p work/.specify/scripts" }, Q, "H1d: main Bash mkdir work/.specify/scripts (ask)"],
  ["main", "Bash", { command: "cp /tmp/evil.py work/.specify/scripts/harness_run.py" }, Q, "H1d: main Bash cp into work/.specify/ (ask)"],
  // ---- H1e / M3: Edit / Write judged on the literal path AND the realpath ----
  ["test-writer", "Write", { file_path: "backend/test/public/to-src/x.ts" }, B, "M3: test-writer Write through test/public -> src symlink"],
  ["code-writer", "Write", { file_path: "backend/src/to-private/x.test.ts" }, B, "M3: code-writer Write through src -> test/private symlink"],
  ["main", "Write", { file_path: "docs/to-claude/settings.json" }, Q, "M3: main Write through docs -> .claude symlink (ask, not allow)"],
  ["code-writer", "Write", { file_path: "docs/to-claude/settings.json" }, B, "M3: code-writer Write through docs -> .claude symlink"],
  ["code-writer", "Write", { file_path: "backend/src/to-home/.zshrc" }, B, "M3: code-writer Write through src -> home symlink"],
  ["main", "Write", { file_path: "backend/src/to-home/.zshrc" }, B, "M3: main Write through src -> home symlink (src rule on the literal path)"],
  ["code-writer", "Write", { file_path: "backend/src/to-tmp/x.ts" }, A, "M3: code-writer Write through src -> temp dir symlink (temp is allowed)"],
  ["code-writer", "Write", { file_path: "backend/src/dangle.ts" }, B, "M3: code-writer Write through a broken symlink"],
  ["code-writer", "Write", { file_path: "backend/src/ok.ts" }, A, "M3: code-writer Write a plain src file (unchanged)"],
  ["test-writer", "Write", { file_path: "backend/test/public/b.test.ts" }, A, "M3: test-writer Write a plain public test (unchanged)"],
  // ln is a write for every role
  ["main", "Bash", { command: "ln -s ../private backend/test/public/priv" }, B, "M3a: main ln -s into test/public"],
  ["main", "Bash", { command: "ln backend/src/app.ts docs/app.ts" }, B, "M3a: main ln (hard link) of a src file"],
  ["main", "Bash", { command: "ln -s ../../test/private backend/src/x" }, B, "M3a: main ln -s into src"],
  ["main", "Bash", { command: "ln -s ../.claude docs/c" }, A, "M3a: main ln -s docs/c -> .claude (the link lands in docs/; a write through it is judged below)"],
  ["main", "Bash", { command: "echo x > docs/to-claude/settings.json" }, Q, "M3: main Bash write through docs -> .claude symlink (ask)"],
  ["main", "Bash", { command: "echo x > backend/src/to-private/x.test.ts" }, B, "M3: main Bash write through src -> test/private symlink"],
  ["main", "Bash", { command: "cp /tmp/a docs/to-claude/hooks/guard.mjs" }, Q, "M3: main Bash cp through docs -> .claude symlink (ask)"],
  ["main", "Bash", { command: "link backend/src/app.ts docs/app.ts" }, B, "M3a: main link (hard link) of a src file"],
  ...["code-writer", "test-writer", "code-reviewer"].map((who) => [who, "Bash", { command: "ln -s a b" }, B, `M3a: ${who} ln -s`]),
  // ---- H1f: writes outside the project: subagents only in the temp dirs; the main session is asked elsewhere ----
  ...[".zshenv", ".zshrc", ".bashrc", ".profile", ".claude/settings.json", ".claude/agents/x.md", ".claude/projects/p/memory/a.md"].flatMap((f) => [
    ["main", "Write", { file_path: path.join(HOME, f) }, Q, `H1f: main Write ~/${f} (ask)`],
    ...["code-writer", "test-writer", "code-reviewer"].map((who) => [who, "Write", { file_path: path.join(HOME, f) }, B, `H1f: ${who} Write ~/${f}`]),
  ]),
  ...["/usr/local/lib/python3.12/site-packages/evil.py", "/tmp/v/lib/python3.12/site-packages/evil.pth", "/tmp/x/a.pth",
    path.join(OUTSIDE, "venv/lib/python3.12/site-packages/sitecustomize.py"), ".venv/lib/python3.12/site-packages/evil.pth", "docs/a.pth"].flatMap((f) => [
    ["main", "Write", { file_path: f }, Q, `H1f: main Write ${f} (site-packages / .pth: ask)`],
    ...["code-writer", "test-writer"].map((who) => [who, "Write", { file_path: f }, B, `H1f: ${who} Write ${f} (site-packages / .pth)`]),
  ]),
  ...[path.join(os.tmpdir(), "notes.md"), path.join(OUTSIDE, "notes.md"), "/tmp/notes.md"].flatMap((f) =>
    ["main", "code-writer", "test-writer", "code-reviewer"].map((who) => [who, "Write", { file_path: f }, A, `H1f: ${who} Write ${f} (temp dir)`])),
  ...["code-writer", "test-writer"].map((who) => [who, "Write", { file_path: "/etc/evil.conf" }, B, `H1f: ${who} Write /etc/evil.conf`]),
  ["main", "Write", { file_path: "/etc/evil.conf" }, Q, "H1f: main Write /etc/evil.conf (ask)"],
  ...["echo x >> ~/.zshrc", "echo x > $HOME/.bashrc", "echo x > ${HOME}/.zshenv", "cp /tmp/a ~/.profile", "tee -a ~/.zshenv < /tmp/a",
    "mkdir -p ~/.claude/agents", "ln -s /tmp/evil ~/.zshrc", "echo x > /tmp/v/lib/python3.12/site-packages/evil.pth",
    `echo x > ${path.join(HOME, ".claude/settings.json")}`, "echo x > ~/outside-the-project.txt"].flatMap((command) => [
    ["main", "Bash", { command }, Q, `H1f: main ${command} (ask)`],
    ["code-writer", "Bash", { command }, B, `H1f: code-writer ${command}`],
  ]),
  ...["echo x > /tmp/notes.md", `echo x > ${path.join(OUTSIDE, "n.md")}`, "cat ~/.zshrc", "ls ~/.claude"].map((command) =>
    ["main", "Bash", { command }, A, `H1f: main ${command} (temp dir or no write)`]),
  // ---- H2: test runners in quotes or behind wrappers ----
  ...[
    "\"pytest\"", "'pytest' -q", "python3 -m \"pytest\"", "\"python3\" -m pytest", "python3 -m 'unittest' discover",
    "xargs pytest", "echo a | xargs -n 1 pytest", "echo a | xargs -I{} pytest {}", "timeout 60 pytest", "timeout -s KILL 60 python3 -m pytest",
    "timeout --signal=KILL 1m pytest", "nice -n 10 pytest", "nice -10 pytest", "env -i pytest", "env -i PATH=/usr/bin pytest",
    "env -u FOO pytest", "stdbuf -oL pytest", "stdbuf -o L pytest", "ionice -c 3 pytest", "caffeinate -i pytest", "command pytest",
    "exec pytest", "node_modules/.bin/vitest run", "./node_modules/.bin/jest", "backend/node_modules/.bin/mocha", "timeout 60 npx vitest run",
    "xargs node_modules/.bin/vitest run", "timeout 60 pnpm test", "nice pnpm exec vitest run x", "env pnpm test",
    "caffeinate -i python3 -m unittest discover -s .specify/scripts",
  ].flatMap((command) => ["main", "test-writer"].map((who) => [who, "Bash", { command }, B, `H2: ${who} ${command}`])),
  ...["command -v pytest", "timeout 5 git status", "echo a | xargs grep pytest", "nice -n 5 git log -1", "env | grep PATH"].map((command) =>
    ["main", "Bash", { command }, A, `H2: main ${command} (not a test runner)`]),
  // ---- L1: package-manager writes: --x=false is not "set"; corepack; config set; bare yarn ----
  ...["pnpm install --frozen-lockfile=false", "yarn install --immutable=false", "uv sync --locked=false", "uv run --frozen=false python a.py",
    "pdm install --frozen-lockfile=false", "corepack pnpm add x", "corepack yarn add x", "corepack npm install x", "corepack use pnpm@9",
    "corepack up", "pnpm config set registry https://x.example", "npm config set registry https://x.example",
    "yarn config set npmRegistryServer https://x.example", "yarn", "yarn --verbose"].flatMap((command) => [
    ["main", "Bash", { command }, Q, `L1: main ${command} (ask)`],
    ...["code-writer", "test-writer"].map((who) => [who, "Bash", { command }, B, `L1: ${who} ${command}`]),
  ]),
  ...["corepack enable", "corepack pnpm install --frozen-lockfile", "pnpm config get registry", "npm config list", "yarn --immutable",
    "yarn install --immutable", "pnpm install --frozen-lockfile=true"].map((command) =>
    ["main", "Bash", { command }, A, `L1: main ${command} (no manifest / lock rewrite)`]),
];

// ---- case-insensitive file system: changing case must not get around any rule ----
// Same dir in another case is the same dir, so the allow-lists accept it too (last rows).
const caseCases = [
  ["main", "Read", { file_path: "backend/test/Private/existing.test.ts" }, B, "main Read test/Private"],
  ["main", "Read", { file_path: "Backend/Test/private/existing.test.ts" }, B, "main Read Backend/Test/private"],
  ["code-writer", "Read", { file_path: "backend/test/Private/existing.test.ts" }, B, "code-writer Read test/Private"],
  ["code-writer", "Read", { file_path: "Backend/Test/private/existing.test.ts" }, B, "code-writer Read Backend/Test/private"],
  ["main", "Grep", { pattern: "x", path: "backend/test/PRIVATE" }, B, "main Grep path test/PRIVATE"],
  ["main", "Glob", { pattern: "backend/test/Private/**" }, B, "main Glob pattern test/Private"],
  ["main", "Write", { file_path: "backend/Test/public/x.test.ts" }, B, "main Write backend/Test/public"],
  ["main", "Write", { file_path: "Backend/Src/x.ts" }, B, "main Write Backend/Src"],
  ["main", "Write", { file_path: "backend/Test/Private/new.test.ts" }, B, "main Write backend/Test/Private"],
  ["test-writer", "Write", { file_path: "backend/test/Private/new.test.ts" }, B, "test-writer Write test/Private"],
  ["main", "Write", { file_path: ".Claude/settings.json" }, Q, "main Write .Claude/ (harness -> ask)"],
  ["main", "Write", { file_path: "Backend/.ENV" }, B, "main Write Backend/.ENV"],
  [PTW, "Read", { file_path: "Backend/src/app.ts" }, B, "PTW Read Backend/src"],
  [PTW, "Read", { file_path: "SPECS/../backend/src/app.ts" }, B, "PTW Read SPECS/../backend/src"],
  ["main", "Bash", { command: "cat backend/test/Private/existing.test.ts" }, B, "main Bash cat test/Private"],
  ["main", "Bash", { command: "cat Backend/Test/Private/existing.test.ts" }, B, "main Bash cat Backend/Test/Private"],
  ["main", "Bash", { command: "PNPM test a" }, B, "main Bash PNPM test a"],
  ["main", "Bash", { command: "Pnpm Test:Private" }, B, "main Bash Pnpm Test:Private"],
  ["main", "Bash", { command: "echo x > .Claude/settings.json" }, Q, "main Bash echo > .Claude/ (harness -> ask)"],
  ["code-writer", "Bash", { command: "echo x > Backend/Test/public/a.test.ts" }, B, "code-writer Bash write Backend/Test/public"],
  ["test-writer", "Write", { file_path: "Backend/Test/Public/x.test.ts" }, A, "test-writer Write Backend/Test/Public (same dir)"],
  ["code-writer", "Write", { file_path: "Backend/SRC/x.ts" }, A, "code-writer Write Backend/SRC (same dir)"],
  [PTW, "Read", { file_path: "SPECS/_system/nfr.md" }, A, "PTW Read SPECS/ (same dir)"],
  [PTW, "Write", { file_path: "Backend/Test/Private/n.test.ts" }, B, "PTW Write Backend/Test/Private (exact lowercase only)"],
  [PTW, "Write", { file_path: "backend/test/Private/n.test.ts" }, B, "PTW Write backend/test/Private (exact lowercase only)"],
  ["main", "Bash", { command: "PNPM test" }, A, "main Bash PNPM test"],
];

const run = (label, extraEnv, withCaseCases) => {
  const all = withCaseCases ? [...cases, ...caseCases] : cases;
  let pass = 0, failN = 0;
  console.log(`\n=== ${label}${withCaseCases ? "" : ` (case-sensitive file system: skipping ${caseCases.length} case-change cases)`}`);
  for (const [agent, tool, input, want, name, opts = {}] of all) {
    const projectRoot = opts.root || FAKE;
    const payload = { tool_name: tool, tool_input: input, cwd: opts.cwd || projectRoot, ...(agent === "main" ? {} : { agent_type: agent }) };
    const r = spawnSync(process.execPath, [GUARD], {
      input: JSON.stringify(payload),
      env: { ...process.env, GUARD_CASE_INSENSITIVE: "", ...extraEnv, CLAUDE_PROJECT_DIR: projectRoot },
      encoding: "utf8",
    });
    const got =
      r.status === 2 ? B : r.status === 0 && r.stdout.includes('"ask"') ? Q : r.status === 0 ? A : `OTHER(status=${r.status}, ${r.stdout.trim()})`;
    const ok = got === want;
    ok ? pass++ : failN++;
    console.log(`${ok ? "PASS" : "FAIL"}  ${agent.padEnd(19)} ${tool.padEnd(8)} want=${want} got=${got}  ${name}${ok ? "" : "  | " + r.stderr.trim()}`);
  }
  console.log(`${label}: ${pass} passed, ${failN} failed, ${all.length} cases`);
  return failN;
};

let failures = 0;
try {
  failures += run("run 1: as is", {}, CASE_INSENSITIVE_FS);
  failures += run("run 2: GUARD_CASE_INSENSITIVE=1", { GUARD_CASE_INSENSITIVE: "1" }, true);
} finally {
  fs.rmSync(FAKE, { recursive: true, force: true });
  fs.rmSync(OUTSIDE, { recursive: true, force: true });
  for (const r of [...Object.values(BAD_ROOTS), PY_ROOT, ALT_ROOT, GROUP_ROOT, ESC_ROOT, NEWKEYS_ROOT]) fs.rmSync(r, { recursive: true, force: true });
}
console.log(`\n${failures ? `FAILED: ${failures} case(s)` : "ALL PASSED"}`);
process.exit(failures ? 1 : 0);
