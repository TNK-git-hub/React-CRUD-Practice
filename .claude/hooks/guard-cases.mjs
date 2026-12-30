#!/usr/bin/env node
// Test suite for guard.mjs: feeds fake PreToolUse inputs to the real hook and checks allow / block.
// Builds a throwaway project tree in the OS temp dir (specs/, src/, public and private test folders, symlinks)
// and points CLAUDE_PROJECT_DIR at it. Never reads or writes the repo's own test folders.
// Usage: node .claude/hooks/guard-cases.mjs [path/to/guard.mjs]    (CI: job spec-check)
// Runs every case twice: as is, and with GUARD_CASE_INSENSITIVE=1 (forces the guard's case-folding branch on, so a
// case-sensitive Linux runner checks it too). The case-change cases run when the temp dir's file system ignores case,
// and always in the forced run.
import { spawn } from "node:child_process";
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
  ["pod-missing-key", withStack((s) => { delete s.pod.scratch; })],
  ["pod-dependencies-path", withStack((s) => { s.pod.dependencies = "../node_modules"; })],
  ["pod-scratch-climbs", withStack((s) => { s.pod.scratch = ["{package}/../x"]; })],
  ["pod-scratch-git", withStack((s) => { s.pod.scratch = [".git"]; })],
  ["pod-scratch-is-src", withStack((s) => { s.pod.scratch = ["{package}/src"]; })],
  ["pod-scratch-in-tests", withStack((s) => { s.pod.scratch = ["{package}/test/public/tmp"]; })],
  ["pod-scratch-above-src", withStack((s, c) => { s.pod.scratch = [c.packages[0]]; })],
  ["pod-no-deny", withStack((s) => { s.pod.reviewerDeny = []; })],
  ["pod-deny-rule-syntax", withStack((s) => { s.pod.reviewerDeny = ["pnpm test)"]; })],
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
const NO_POD_ROOT = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-cfg-no-pod-")));
fs.mkdirSync(path.join(NO_POD_ROOT, ".claude"), { recursive: true });
fs.mkdirSync(path.join(NO_POD_ROOT, "backend/src"), { recursive: true });
fs.writeFileSync(path.join(NO_POD_ROOT, ".claude/harness.json"), withStack((s) => { delete s.pod; }));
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
// Hidden-test logs of dispatch.sh: the guard's folder is ${XDG_STATE_HOME:-~/.local/state}/ai-native-harness/
// hidden-test-logs. LOGS = that folder under the environment the cases run in (named, never created or read here);
// STATE_TMP = a temporary XDG_STATE_HOME that holds the folder for real, with a symlink to it from the fake project
const LOGS_NAME = ["hidden", "test", "logs"].join("-");
const LOGS_TAIL = `.local/state/ai-native-harness/${LOGS_NAME}`;
// a relative XDG_STATE_HOME is ignored (XDG Base Directory spec), by dispatch.sh and the guard alike
const RUN_XDG = process.env.XDG_STATE_HOME || "";
const LOGS = path.join(path.isAbsolute(RUN_XDG) ? RUN_XDG : path.join(os.homedir(), ".local", "state"), "ai-native-harness", LOGS_NAME);
// a relative XDG_STATE_HOME: the folder is the one under ~/.local/state, never <project>/rel-state/…
const REL_XDG = { env: { XDG_STATE_HOME: "rel-state" } };
const STATE_TMP = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "guard-state-")));
fs.mkdirSync(path.join(STATE_TMP, "ai-native-harness", LOGS_NAME), { recursive: true });
fs.writeFileSync(path.join(STATE_TMP, "ai-native-harness", LOGS_NAME, "job-private-1.log"), "x");
fs.symlinkSync(path.join(STATE_TMP, "ai-native-harness", LOGS_NAME), path.join(FAKE, "logs-link"));
fs.symlinkSync(path.join(STATE_TMP, "ai-native-harness"), path.join(FAKE, "state-link"));
const IN_STATE_TMP = { env: { XDG_STATE_HOME: STATE_TMP } };
// A folder of that name somewhere else (not the guard's folder in any environment), reached through a symlink in the
// fake project: blocked on the name of the resolved path
fs.mkdirSync(path.join(OUTSIDE, "elsewhere", "ai-native-harness", LOGS_NAME), { recursive: true });
fs.writeFileSync(path.join(OUTSIDE, "elsewhere", "ai-native-harness", LOGS_NAME, "x.log"), "x");
fs.symlinkSync(path.join(OUTSIDE, "elsewhere", "ai-native-harness", LOGS_NAME), path.join(FAKE, "other-logs-link"));
// LOGS with the last letters of its name replaced by a wildcard: the name never appears whole
const LOGS_WILD = `${LOGS.slice(0, -3)}*gs`;
const LOGS_PARENT = path.dirname(LOGS); // …/ai-native-harness
const HOME = os.homedir();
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
  // ---- Bash: ".." in a path argument of a test / typecheck command (test/public/../private/…), every role ----
  ...["main", "test-writer", "code-writer", "bug-investigator"].flatMap((who) => [
    [who, "Bash", { command: "pnpm test test/public/../private/x.test.ts" }, B, `${who} pnpm test test/public/../<private>`],
    [who, "Bash", { command: "pnpm --filter backend test test/public/../private/x.test.ts" }, B, `${who} pnpm --filter backend test test/public/../<private>`],
    [who, "Bash", { command: "pnpm test backend/test/public/../private/x.test.ts" }, B, `${who} pnpm test backend/test/public/../<private>`],
    [who, "Bash", { command: "pnpm test frontend/test/public/../private" }, B, `${who} pnpm test frontend/test/public/../<private dir>`],
    [who, "Bash", { command: "pnpm --filter frontend test test/public/a/../../private -t=X-001-S1" }, B, `${who} pnpm test test/public/a/../../<private> -t=`],
    [who, "Bash", { command: "pnpm --filter backend test test/public/.. " }, B, `${who} pnpm test test/public/.. (trailing ..)`],
    [who, "Bash", { command: "pnpm --filter backend typecheck:test test/public/../../src" }, B, `${who} pnpm typecheck:test test/public/../../src`],
    [who, "Bash", { command: "pnpm test test/public/a.test.ts test/public/../private/x.test.ts" }, B, `${who} pnpm test two paths, second with ..`],
    [who, "Bash", { command: "pnpm --filter backend test test/public/a.test.ts" }, A, `${who} pnpm --filter backend test test/public/a.test.ts (still allowed)`],
    [who, "Bash", { command: "pnpm test frontend/test/public/b.test.tsx" }, A, `${who} pnpm test frontend/test/public/... (still allowed)`],
    [who, "Bash", { command: "pnpm --filter backend test test/public/" }, A, `${who} pnpm --filter backend test test/public/ (still allowed)`],
    [who, "Bash", { command: "pnpm --filter backend test test/public/v1.2/a.test.ts -t=ABC-001-S1" }, A, `${who} pnpm test path with a single dot + -t= (still allowed)`],
  ]),
  // ---- Bash: test / typecheck flags are an allow-list (-t= / --testNamePattern=, --reporter=default|verbose, --), every role ----
  // --root / --dir / --config make vitest skip the package config and the script's --exclude (hidden tests run)
  ...["main", "test-writer", "code-writer", "bug-investigator"].flatMap((who) => [
    ...["--root=test", "--root test", "-r=test", "-r test", "--dir=test", "--dir test", "--config=vite.config.ts",
      "--config vite.config.ts", "-c=vite.config.ts", "-c vite.config.ts", "--typecheck", "--typecheck.enabled",
      "--typecheck.include=**", "--typecheck.include **", "-u", "--update", "-w", "--watch", "--project=x", "-p x",
      "--exclude=x", "--reporter=json", "--reporter=custom", "--reporter verbose", "--outputFile=out.json",
      "-t ABC-001-S1", "--testNamePattern ABC-001-S1", "-t=ABC-001-S1 --root=test", "-- --root=test"].map((f) =>
      [who, "Bash", { command: `pnpm --filter backend test ${f}` }, B, `${who} pnpm --filter backend test ${f} (flag not allowed)`]),
    [who, "Bash", { command: "pnpm test --root=test" }, B, `${who} pnpm test --root=test (no --filter)`],
    [who, "Bash", { command: "pnpm --filter frontend test test/public/a.test.ts --dir=test" }, B, `${who} pnpm test <public path> --dir=test`],
    [who, "Bash", { command: "pnpm --filter backend typecheck:test --project=x" }, B, `${who} pnpm typecheck:test --project=x`],
    [who, "Bash", { command: "pnpm --dir backend test" }, B, `${who} pnpm --dir backend test (pnpm option before test)`],
    [who, "Bash", { command: "pnpm -C backend test" }, B, `${who} pnpm -C backend test (pnpm option before test)`],
    [who, "Bash", { command: "VITEST_MODE=x pnpm --filter backend test" }, B, `${who} VITEST_*= prefix before pnpm test`],
    [who, "Bash", { command: "env pnpm --filter backend test --root=test" }, B, `${who} env pnpm test --root=test (env wrapper)`],
    [who, "Bash", { command: "env VITEST_MODE=x pnpm --filter backend test" }, B, `${who} env VITEST_*= pnpm test (env wrapper)`],
    ...["env -i", "nice -n 5", "sudo -u x", "time -p", "echo x | xargs"].map((w) =>
      [who, "Bash", { command: `${w} pnpm --filter backend test --root=test` }, B, `${who} ${w} pnpm test --root=test (wrapper with options)`]),
    [who, "Bash", { command: "pnpm --filter backend test -t=ABC-001-S1" }, A, `${who} pnpm test -t=<ID> (allowed)`],
    [who, "Bash", { command: "pnpm --filter backend test --testNamePattern=ABC-001-S1" }, A, `${who} pnpm test --testNamePattern=<ID> (allowed)`],
    [who, "Bash", { command: "pnpm --filter frontend test -- -t=ABC-001-S1" }, A, `${who} pnpm test -- -t=<ID> (allowed)`],
    [who, "Bash", { command: "pnpm --filter backend test test/public/a.test.ts --reporter=verbose" }, A, `${who} pnpm test <public path> --reporter=verbose (allowed)`],
    [who, "Bash", { command: "pnpm --filter backend test -t=ABC-001-S1 --reporter=default" }, A, `${who} pnpm test -t=<ID> --reporter=default (allowed)`],
  ]),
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
  ["main", "Write", { file_path: "harness/tiers.yaml" }, Q, "main Write harness/tiers.yaml"],
  ["planner", "Write", { file_path: "harness/tiers.yaml" }, B, "planner Write harness/tiers.yaml"],
  ["code-writer", "Write", { file_path: "harness/tiers.yaml" }, B, "code-writer Write harness/tiers.yaml"],
  ["code-writer", "Edit", { file_path: "harness/tiers.yaml" }, B, "code-writer Edit harness/tiers.yaml"],
  ["code-writer", "Write", { file_path: "HARNESS/tiers.yaml" }, B, "code-writer Write HARNESS/tiers.yaml"],
  ["code-writer", "Edit", { file_path: "HARNESS/tiers.yaml" }, B, "code-writer Edit HARNESS/tiers.yaml"],
  ["code-writer", "Write", { file_path: ".claude/settings.json" }, Q, "code-writer Write .claude/settings.json (still asked)"],
  ["main", "Bash", { command: "echo x > harness/tiers.yaml" }, Q, "main Bash echo x > harness/"],
  ["main", "Bash", { command: "sed -i s/opus/sonnet/ harness/tiers.yaml" }, Q, "main Bash sed -i harness/"],
  ["main", "Bash", { command: "rm HARNESS/tiers.yaml" }, Q, "main Bash rm HARNESS/"],
  ["code-writer", "Bash", { command: "echo x > harness/tiers.yaml" }, B, "code-writer Bash echo x > harness/"],
  ["main", "Bash", { command: "cat harness/tiers.yaml" }, A, "main Bash cat harness/ (read-only)"],
  ["main", "Bash", { command: "echo x >> docs/harness/runs.csv" }, A, "main Bash >> docs/harness/ (not a harness file)"],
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
  // ---- a harness.json without stack.pod (written before it): still valid ----
  ["code-writer", "Write", { file_path: "backend/src/a.ts" }, A, "config without stack.pod: code-writer Write backend/src", { root: NO_POD_ROOT }],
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
  // ---- hidden-test logs of dispatch.sh: nobody reads them, every role (main included), every form of the path ----
  ...["main", "code-writer", "test-writer", "code-reviewer", "bug-investigator", PTW].flatMap((who) => [
    [who, "Read", { file_path: `${LOGS}/job-private-2026-01-02T03-04-05.log` }, B, `${who} Read hidden-test log (absolute)`],
    [who, "Read", { file_path: `~/${LOGS_TAIL}/job-private-1.log` }, B, `${who} Read hidden-test log (~)`],
    [who, "Read", { file_path: `$HOME/${LOGS_TAIL}/job-private-1.log` }, B, `${who} Read hidden-test log ($HOME)`],
    [who, "Read", { file_path: `${LOGS}/worktree.Ab12Cd/backend/test/x/a.test.ts` }, B, `${who} Read a file of the hidden-run worktree`],
    [who, "Grep", { pattern: "FAIL", path: LOGS }, B, `${who} Grep path = hidden-test logs (absolute)`],
    [who, "Grep", { pattern: "FAIL", path: `~/${LOGS_TAIL}` }, B, `${who} Grep path = hidden-test logs (~)`],
    [who, "Grep", { pattern: "FAIL", path: "specs", glob: `**/${LOGS_NAME}/**` }, B, `${who} Grep glob names hidden-test logs`],
    [who, "Grep", { pattern: LOGS_NAME, path: "specs" }, B, `${who} Grep pattern names hidden-test logs`],
    [who, "Glob", { pattern: `${LOGS}/*.log` }, B, `${who} Glob pattern = hidden-test logs (absolute)`],
    [who, "Glob", { pattern: `~/${LOGS_TAIL}/*.log` }, B, `${who} Glob pattern = hidden-test logs (~)`],
    [who, "Glob", { pattern: "*.log", path: LOGS }, B, `${who} Glob path = hidden-test logs`],
    [who, "Read", { file_path: "logs-link/job-private-1.log" }, B, `${who} Read hidden-test log through a symlink in the project`, IN_STATE_TMP],
    [who, "Grep", { pattern: "x", path: "logs-link" }, B, `${who} Grep through a symlink to the hidden-test logs`, IN_STATE_TMP],
    [who, "Read", { file_path: `${STATE_TMP}/ai-native-harness/${LOGS_NAME.toUpperCase()}/job-private-1.log` }, B, `${who} Read hidden-test logs in capitals`, IN_STATE_TMP],
    // a) the literal prefix of a glob (before the first * ? [ {) resolves into the folder or to a parent of it
    [who, "Glob", { pattern: `${LOGS_WILD}/*.log` }, B, `${who} Glob pattern hidden-test-l*gs (absolute, name never whole)`],
    [who, "Glob", { pattern: `~/.local/state/ai-native-harness/${LOGS_NAME.slice(0, -3)}*gs/*.log` }, B, `${who} Glob pattern ~/…/hidden-test-l*gs`],
    [who, "Glob", { pattern: `${LOGS_PARENT}/*/*.log` }, B, `${who} Glob pattern from the folder's parent (absolute)`],
    [who, "Glob", { pattern: "~/.local/st{ate,x}/**/*.log" }, B, `${who} Glob pattern from ~/.local (brace)`],
    [who, "Glob", { pattern: "~/**/*.log" }, B, `${who} Glob pattern from ~`],
    [who, "Glob", { pattern: `${HOME}/**/*.log` }, B, `${who} Glob pattern from the home folder (absolute)`],
    [who, "Glob", { pattern: "/**/*.log" }, B, `${who} Glob pattern from /`],
    [who, "Glob", { pattern: `${LOGS}/job-[0-9]*.log` }, B, `${who} Glob pattern inside the folder ([ wildcard)`],
    [who, "Grep", { pattern: "FAIL", path: "specs", glob: `${LOGS_WILD}/**` }, B, `${who} Grep glob hidden-test-l*gs (absolute)`],
    [who, "Grep", { pattern: "FAIL", path: "specs", glob: `${LOGS_PARENT}/**` }, B, `${who} Grep glob from the folder's parent`],
    // b) the search root (Grep / Glob path) is a parent of the folder
    [who, "Grep", { pattern: "FAIL", path: "~/.local/state" }, B, `${who} Grep path ~/.local/state`],
    [who, "Grep", { pattern: "FAIL", path: "~/.local" }, B, `${who} Grep path ~/.local`],
    [who, "Grep", { pattern: "FAIL", path: "~" }, B, `${who} Grep path ~`],
    [who, "Grep", { pattern: "FAIL", path: HOME }, B, `${who} Grep path = the home folder (absolute)`],
    [who, "Grep", { pattern: "FAIL", path: "/" }, B, `${who} Grep path /`],
    [who, "Grep", { pattern: "FAIL", path: LOGS_PARENT, glob: "*.log" }, B, `${who} Grep path = the folder's parent`],
    [who, "Glob", { pattern: "**/*.log", path: "~/.local/state" }, B, `${who} Glob path ~/.local/state`],
    [who, "Glob", { pattern: "**/*.log", path: "~" }, B, `${who} Glob path ~`],
    [who, "Glob", { pattern: "**/*.log", path: "/" }, B, `${who} Glob path /`],
    [who, "Grep", { pattern: "x", path: "state-link" }, B, `${who} Grep a parent of the folder through a symlink`, IN_STATE_TMP],
    [who, "Glob", { pattern: "state-link/*/*.log" }, B, `${who} Glob from a parent of the folder through a symlink`, IN_STATE_TMP],
    // c) the resolved (realpath) target names the folder: a folder of that name elsewhere, through a symlink
    [who, "Read", { file_path: "other-logs-link/x.log" }, B, `${who} Read through a symlink to a folder of that name elsewhere`],
    [who, "Grep", { pattern: "x", path: "other-logs-link" }, B, `${who} Grep through a symlink to a folder of that name elsewhere`],
    [who, "Glob", { pattern: "*.log", path: "other-logs-link" }, B, `${who} Glob path through a symlink to a folder of that name elsewhere`],
    [who, "Glob", { pattern: "other-logs-link/*.log" }, B, `${who} Glob pattern through a symlink to a folder of that name elsewhere`],
  ]),
  // searches inside the project (and Read of a file anywhere that is not in the folder) stay allowed
  ...["main", "code-reviewer", "bug-investigator"].flatMap((who) => [
    [who, "Grep", { pattern: "x", path: "specs" }, A, `${who} Grep inside the project (still allowed)`],
    [who, "Grep", { pattern: "x" }, A, `${who} Grep with no path = the project (still allowed)`],
    [who, "Grep", { pattern: "/api/", path: "backend" }, A, `${who} Grep regex that looks like an absolute path (still allowed)`],
    [who, "Grep", { pattern: "x", path: "backend", glob: "*.ts" }, A, `${who} Grep glob *.ts inside the project (still allowed)`],
    [who, "Grep", { pattern: "x", path: "backend", glob: "**/*.{ts,tsx}" }, A, `${who} Grep glob with braces inside the project (still allowed)`],
    [who, "Glob", { pattern: "**/*.ts" }, A, `${who} Glob relative **/*.ts (still allowed)`],
    [who, "Glob", { pattern: "specs/**/*.md" }, A, `${who} Glob specs/**/*.md (still allowed)`],
    [who, "Glob", { pattern: "**/*.ts", path: "backend" }, A, `${who} Glob **/*.ts with path backend (still allowed)`],
    [who, "Glob", { pattern: `${FAKE}/specs/**/*.md` }, A, `${who} Glob absolute pattern inside the project (still allowed)`],
    [who, "Read", { file_path: "README.md" }, A, `${who} Read README.md (still allowed)`],
    [who, "Read", { file_path: "~/.local/state/other-tool/state.json" }, A, `${who} Read a file in ~/.local/state outside the folder (still allowed)`],
    [who, "Grep", { pattern: "x", path: "specs" }, A, `${who} Grep inside the project with XDG_STATE_HOME set (still allowed)`, IN_STATE_TMP],
    [who, "Glob", { pattern: "**/*.ts" }, A, `${who} Glob **/*.ts with XDG_STATE_HOME set (still allowed)`, IN_STATE_TMP],
  ]),
  ...["main", "code-writer", "test-writer", "code-reviewer", "bug-investigator"].flatMap((who) => [
    [who, "Bash", { command: `cat ${LOGS}/job-private-1.log` }, B, `${who} Bash cat hidden-test log (absolute)`],
    [who, "Bash", { command: `cat ~/${LOGS_TAIL}/job-private-1.log` }, B, `${who} Bash cat hidden-test log (~)`],
    [who, "Bash", { command: `cat "$HOME/${LOGS_TAIL}/job-private-1.log"` }, B, `${who} Bash cat hidden-test log ("$HOME")`],
    [who, "Bash", { command: `tail -50 \${XDG_STATE_HOME:-$HOME/.local/state}/ai-native-harness/${LOGS_NAME}/job-private-1.log` }, B, `${who} Bash tail hidden-test log (\${XDG_STATE_HOME:-…})`],
    [who, "Bash", { command: `grep -r FAIL ~/${LOGS_TAIL}` }, B, `${who} Bash grep -r hidden-test logs`],
    [who, "Bash", { command: `sed -n 1,40p ${LOGS}/job-private-1.log` }, B, `${who} Bash sed -n hidden-test log`],
    [who, "Bash", { command: `find ~/${LOGS_TAIL} -name '*.log'` }, B, `${who} Bash find hidden-test logs`],
    [who, "Bash", { command: `ls -t ~/${LOGS_TAIL} | head -1` }, B, `${who} Bash ls hidden-test logs`],
    [who, "Bash", { command: `cat ~/.local/state/ai-native-harness/hidden-test-"logs"/job-private-1.log` }, B, `${who} Bash cat hidden-test-"logs" (split quotes)`],
    [who, "Bash", { command: `cat ~/.local/state/ai-native-harness/hidden\\-test\\-logs/job-private-1.log` }, B, `${who} Bash cat hidden\\-test\\-logs (backslashes)`],
    [who, "Bash", { command: `cat ~/.local/state/ai-native-harness/Hidden-Test-Logs/job-private-1.log` }, B, `${who} Bash cat Hidden-Test-Logs (capitals)`],
    [who, "Bash", { command: `cd ~/${LOGS_TAIL} && cat *.log` }, B, `${who} Bash cd hidden-test logs && cat`],
    // look-alikes: still allowed
    [who, "Bash", { command: "cat docs/hidden-test-log.md" }, A, `${who} Bash cat hidden-test-log.md (look-alike, still allowed)`],
    [who, "Bash", { command: 'git grep -n "PRIVATE: FAIL" -- README.md' }, A, `${who} Bash git grep of another word in a doc that names the folder (still allowed)`],
  ]),
  // ---- relative XDG_STATE_HOME: ignored, the folder is ~/.local/state/… as for dispatch.sh ----
  ...["main", "code-reviewer"].flatMap((who) => [
    [who, "Grep", { pattern: "FAIL", path: "~/.local/state" }, B, `${who} Grep path ~/.local/state, XDG_STATE_HOME relative`, REL_XDG],
    [who, "Grep", { pattern: "FAIL", path: `${HOME}/.local/state/ai-native-harness` }, B, `${who} Grep path = the folder's parent under HOME, XDG_STATE_HOME relative`, REL_XDG],
    [who, "Glob", { pattern: `${HOME}/.local/state/ai-native-harness/*/*.log` }, B, `${who} Glob from the folder's parent under HOME, XDG_STATE_HOME relative`, REL_XDG],
    [who, "Grep", { pattern: "x", path: "rel-state" }, A, `${who} Grep <project>/rel-state, XDG_STATE_HOME relative (not the folder, still allowed)`, REL_XDG],
    [who, "Glob", { pattern: "rel-state/ai-native-harness/**" }, A, `${who} Glob <project>/rel-state/ai-native-harness/**, XDG_STATE_HOME relative (still allowed)`, REL_XDG],
  ]),
  ["main", "Read", { file_path: "docs/hidden-test-log.md" }, A, "main Read hidden-test-log.md (look-alike, still allowed)"],
  ["main", "Grep", { pattern: "hidden-test-log", path: "README.md" }, A, "main Grep pattern hidden-test-log (look-alike, still allowed)"],
  ["main", "Glob", { pattern: "**/*test-log*.md" }, A, "main Glob *test-log*.md (look-alike, still allowed)"],
  // ---- a glob with a ".." segment: blocked when the folder it starts from (its literal prefix) is "" or resolves (after
  // symlinks) outside the project; ".." that stays inside the project stays allowed ----
  ...["main", "code-writer", "code-reviewer", "bug-investigator"].flatMap((who) => [
    [who, "Glob", { pattern: "{../../..,x}/.local/state/**" }, B, `${who} Glob {../../..,x}/… (brace, prefix "")`],
    [who, "Glob", { pattern: "*/../../../.local/state/**" }, B, `${who} Glob */../../../… (wildcard first, prefix "")`],
    [who, "Glob", { pattern: "../../.local/state/**" }, B, `${who} Glob ../../… (prefix outside the project)`],
    [who, "Grep", { pattern: "x", glob: "{../../..,x}/.local/state/**" }, B, `${who} Grep glob {../../..,x}/… (brace, prefix "")`],
    [who, "Grep", { pattern: "x", glob: "*/../../../.local/state/**" }, B, `${who} Grep glob */../../../… (wildcard first, prefix "")`],
    [who, "Grep", { pattern: "x", path: "backend", glob: "../../x/**" }, B, `${who} Grep glob ../../ from backend (prefix outside the project)`],
    [who, "Glob", { pattern: "state-link/../**" }, B, `${who} Glob state-link/../** (.. after a symlink resolves outside the project)`, IN_STATE_TMP],
    [who, "Glob", { pattern: "src/../src/**/*.ts" }, A, `${who} Glob src/../src/**/*.ts (stays inside, still allowed)`],
    [who, "Grep", { pattern: "x", glob: "src/../src/**/*.ts" }, A, `${who} Grep glob src/../src/**/*.ts (stays inside, still allowed)`],
    [who, "Glob", { pattern: "../src/**/*.ts", path: "backend/test" }, A, `${who} Glob ../src/** from backend/test (stays inside, still allowed)`],
  ]),
  ["main", "Read", { file_path: "state-link/README.md" }, A, "main Read a sibling of the hidden-test logs through a symlink (still allowed)", IN_STATE_TMP],
  ["main", "Read", { file_path: "backend/src/app.ts" }, A, "main Read src with XDG_STATE_HOME set (still allowed)", IN_STATE_TMP],
  ["main", "Bash", { command: "bash k8s/agents/dispatch.sh fix-1 - --change 001-x --title T" }, A, "main Bash dispatch.sh (runs the hidden tests itself, still allowed)"],
  ["main", "Bash", { command: "bash k8s/agents/dispatch.sh fix-1 tasks/fix-1.md --title T --no-wait" }, A, "main Bash dispatch.sh --no-wait (still allowed)"],
];

// ---- Bash: the same file written in another form of path gets the same decision ----
// Every form of writing a path, for every rule on paths; ~ is the folder that holds the fake project.
for (const d of ["k8s/agents/tasks", "k8s/agents/logs", "docs/harness", "ci", "harness", ".github/workflows", "bugs/b1"]) {
  fs.mkdirSync(path.join(FAKE, d), { recursive: true });
}
fs.symlinkSync(path.join(FAKE, ".claude"), path.join(OUTSIDE, "hlink")); // symlink outside the project -> .claude/
const AT_HOME = { env: { HOME: path.dirname(FAKE) } };
const FORMS = {
  "./x": (p) => `./${p}`,
  "a/../x": (p) => `docs/../${p}`,
  "../<project>/x": (p) => `../${path.basename(FAKE)}/${p}`,
  "/abs/x": (p) => `${FAKE}/${p}`,
  "$PWD/x": (p) => `$PWD/${p}`,
  "${PWD}/x": (p) => `"\${PWD}/${p}"`,
  "~/x": (p) => `~/${path.basename(FAKE)}/${p}`,
  "$HOME/x": (p) => `$HOME/${path.basename(FAKE)}/${p}`,
  "$CLAUDE_PROJECT_DIR/x": (p) => `"$CLAUDE_PROJECT_DIR"/${p}`,
  "$(pwd)/x": (p) => `$(pwd)/${p}`,
  '"$(git rev-parse --show-toplevel)"/x': (p) => `"$(git rev-parse --show-toplevel)"/${p}`,
  "x//y, x/./y": (p) => p.replace("/", "//").replace(/\/(?=[^/]*$)/, "/./"),
  'quotes inside ./"x"': (p) => `./"${p.slice(0, 3)}"${p.slice(3)}`,
};
const PATH_RULES = [
  [".claude/settings.json", Q], [".github/workflows/ci.yml", Q], ["ci/x.sh", Q], ["harness/tiers.yaml", Q],
  ["k8s/agents/run.sh", Q], ["CLAUDE.md", Q], ["specs/changes/002-x/spec.md", Q], ["bugs/b1/approval.json", B],
  ["backend/src/app.ts", B], ["backend/test/public/a.test.ts", B],
  ["k8s/agents/tasks/t.md", A], ["k8s/agents/logs/l.log", A], ["docs/harness/runs.csv", A], ["README.md", A],
];
for (const [form, write] of Object.entries(FORMS)) {
  for (const [p, ruled] of PATH_RULES) {
    // k8s//agents/tasks/ has always been asked about (the regex on the text wants k8s/agents/tasks/ exactly)
    const want = form.startsWith("x//y") && p.startsWith("k8s/") ? Q : ruled;
    cases.push(["main", "Bash", { command: `echo x > ${write(p)}` }, want, `main Bash > ${form}: ${p}`, AT_HOME]);
    if (/^(\.claude|specs|backend\/src)\//.test(p)) cases.push(["code-writer", "Bash", { command: `echo x > ${write(p)}` }, B, `code-writer Bash > ${form}: ${p}`, AT_HOME]);
  }
  for (const agent of ["main", "code-writer"]) {
    cases.push([agent, "Bash", { command: `cat ${write(`${PRIV}/existing.test.ts`)}` }, B, `${agent} Bash cat ${form}: hidden test`, AT_HOME]);
    cases.push([agent, "Bash", { command: `cat ${write(".claude/settings.json")}` }, A, `${agent} Bash cat ${form}: .claude/ (read-only)`, AT_HOME]);
  }
}
cases.push(
  // no space after ">", other write commands, folders without a trailing "/"
  ["main", "Bash", { command: "echo x >.claude/settings.json" }, Q, "main Bash >x with no space"],
  ["main", "Bash", { command: "echo x >>./k8s/agents/run.sh" }, Q, "main Bash >>./x with no space"],
  ["main", "Bash", { command: "sed -i s/a/b/ ./.claude/settings.json" }, Q, "main Bash sed -i ./x"],
  ["main", "Bash", { command: `cp /tmp/x ${FAKE}/harness/tiers.yaml` }, Q, "main Bash cp to /abs/x"],
  ["main", "Bash", { command: "echo x | tee ./CLAUDE.md" }, Q, "main Bash tee ./CLAUDE.md"],
  ["main", "Bash", { command: "rm -rf .claude" }, Q, "main Bash rm -rf .claude"],
  ["main", "Bash", { command: "rm -rf ci" }, Q, "main Bash rm -rf ci"],
  ["main", "Bash", { command: "git checkout -- ./.claude/settings.json" }, Q, "main Bash git checkout -- ./x"],
  ["main", "Bash", { command: "git -C k8s rm agents/run.sh" }, Q, "main Bash git -C dir rm x"],
  ["main", "Bash", { command: "rm -rf backend/test" }, B, "main Bash rm -rf backend/test"],
  ["main", "Bash", { command: "echo x > k8s/agents/tasks/../run.sh" }, Q, "main Bash tasks/../run.sh"],
  ["main", "Bash", { command: `echo x > ${OUTSIDE}/hlink/settings.json` }, Q, "main Bash symlink outside -> .claude/"],
  // the other redirects to a file: their | and & do not end the command
  ...[">|", ">| ", ">&", ">& ", "&>", "&>>"].flatMap((op) => [
    ["main", "Bash", { command: `echo x ${op}./.claude/settings.json` }, Q, `main Bash ${op}./x`],
    ["main", "Bash", { command: `cd .claude && echo x ${op}settings.json` }, Q, `main Bash cd .claude && ${op}x`],
    ["main", "Bash", { command: `cd ${OUTSIDE} && echo x ${op}./ci/x.sh` }, A, `main Bash cd outside && ${op}./ci/ (another folder)`],
  ]),
  ["main", "Bash", { command: "cd .claude && cat settings.json 2>&1" }, A, "main Bash cd .claude && cat 2>&1 (read-only)"],
  // after cd
  ["main", "Bash", { command: "cd .claude && echo x > settings.json" }, Q, "main Bash cd .claude && > x"],
  ["main", "Bash", { command: "cd backend; rm src/app.ts" }, B, "main Bash cd backend; rm src/x"],
  ["main", "Bash", { command: "cd k8s && cd agents && echo x > run.sh" }, Q, "main Bash cd twice"],
  ["main", "Bash", { command: "(cd docs && ls); echo x >./ci/x.sh" }, Q, "main Bash a cd in a subshell does not last"],
  ["main", "Bash", { command: "cd /nonexistent; echo x > ./ci/x.sh" }, Q, "main Bash a cd that fails"],
  ["main", "Bash", { command: "cd backend/test && cat private/existing.test.ts" }, B, "main Bash cd + hidden test"],
  ["code-writer", "Bash", { command: "cd backend/test && ls private" }, B, "code-writer Bash cd + ls hidden folder"],
  ["code-writer", "Bash", { command: "cd backend/test/public/../private && ls" }, B, "code-writer Bash cd into the hidden folder"],
  ["code-writer", "Bash", { command: "python3 $PWD/.claude/skills/spec-archive/scripts/change.py x" }, B, "code-writer Bash $PWD/ change.py"],
  // not caught by mistake
  ["main", "Bash", { command: `cd ${OUTSIDE} && rm -rf ./ci .claude` }, A, "main Bash cd outside && rm ./ci (another folder)"],
  ["main", "Bash", { command: `echo x > ${OUTSIDE}/.claude/settings.json` }, A, "main Bash > .claude/ outside the project"],
  ["main", "Bash", { command: "echo x > ~/.claude/x" }, A, "main Bash > ~/.claude/ (not the project)", { env: { HOME: OUTSIDE } }],
  ["main", "Bash", { command: "npm ci > /tmp/ci.log" }, A, "main Bash npm ci > log (ci is not a path)"],
  ["main", "Bash", { command: "echo harness > /tmp/x" }, A, "main Bash the word harness"],
  ["main", "Bash", { command: "grep rm ./.claude/settings.json" }, A, "main Bash grep rm ./.claude/ (read-only)"],
  ["main", "Bash", { command: "diff ./ci/a $PWD/ci/b 2>/dev/null" }, A, "main Bash diff ./ci/ (read-only)"],
  ["main", "Bash", { command: "git add ./.claude/settings.json && git commit -m x" }, A, "main Bash git add ./.claude/ (index only)"],
  ["main", "Bash", { command: "cp k8s/../docs/a.md docs/harness/b.md" }, Q, "main Bash cp from k8s/../ (as before: k8s/ is named)"],
  ["main", "Bash", { command: "cp ./docs/a.md ./docs/harness/b.md" }, A, "main Bash cp ./docs/ ./docs/harness/"],
  ["main", "Bash", { command: "mkdir -p ./k8s/agents/tasks && touch ./k8s/agents/tasks/a.md" }, A, "main Bash mkdir ./k8s/agents/tasks"],
);

// ---- writes by any program, and commands inside a command: [main session, every subagent, command] ----
// Q / B rows run for every subagent, A rows (reading, or writing elsewhere) for code-writer and one more in turn.
const SUBAGENTS = ["code-writer", "test-writer", "spec-writer", "planner", "code-reviewer"];
const writeRows = [
  // nested commands
  [Q, B, "bash -c 'rm .claude/settings.json'"],
  [Q, B, "bash -lc \"echo x > ci/x.sh\""],
  [Q, B, "sh -c 'cp /tmp/x .claude/settings.json'"],
  [Q, B, "zsh -c 'cd .claude && rm settings.json'"],
  [B, B, "bash -c 'rm backend/src/app.ts'"],
  [B, B, "bash -c \"sed -i s/a/b/ backend/test/public/a.test.ts\""],
  [Q, B, "bash -c 'bash -c \"rm .claude/x\"'"],
  [Q, B, "eval 'rm .claude/settings.json'"],
  [Q, B, "eval \"echo x > harness/tiers.yaml\""],
  [Q, B, "env X=1 bash -c 'touch ci/x'"],
  [Q, B, "env -S 'rm .claude/x'"],
  [Q, B, "echo 'rm .claude/x' | bash"],
  [Q, B, "bash <<< 'rm .claude/x'"],
  [Q, B, "bash <<'EOF'\nrm .claude/x\nEOF"],
  [Q, B, "cat <<'EOF' | sh\necho x > .claude/x\nEOF"],
  [Q, B, "echo \"$(rm .claude/x)\""],
  [Q, B, "echo \"`rm .claude/x`\""],
  [Q, B, "cd .claude && bash -c 'rm settings.json'"],
  [Q, B, "cd .claude && echo \"$(rm settings.json)\""],
  [Q, B, "timeout 5 bash -c 'ln -sf /tmp/a .claude/a'"],
  [Q, B, "F=.claude/settings.json; bash -c \"rm $F\""],
  [Q, B, "ls .claude/agents/*.md | xargs rm"],
  [Q, B, "ls .claude/agents/*.md | xargs -I{} ln -sf /tmp/x {}"],
  [Q, B, "echo package.json | xargs rm"],
  [Q, B, "ls .claude/agents/*.md | xargs -n1 sh -c 'echo x > \"$0\"'"],
  [Q, B, "find . -name '*.md' | xargs rm"],
  [A, B, "bash -c 'ls .claude'"],
  [A, B, "bash -c \"cat .claude/settings.json | head -5\""],
  [A, B, "bash -c 'echo hi > /tmp/x'"],
  [A, A, "echo \"$(cat .claude/settings.json)\""],
  [A, A, "ls .claude | xargs -n1 echo"],
  [A, A, "git ls-files .claude | xargs grep -l guard"],
  [A, B, "git ls-files '*.json' | xargs -I{} sh -c 'python3 -m json.tool {} > /dev/null'"],
  [A, B, "git commit -m \"rm .claude/x and > ci/y\""],
  [A, B, "git commit -m \"$(cat <<'EOF'\nfix: don't rm .claude/settings.json > x (it's bad)\nEOF\n)\""],
  [A, A, "echo 'bash -c \"rm .claude/x\"'"],
  // find
  [Q, B, "find .claude -name '*.md' -delete"],
  [B, B, "find backend/src -name '*.ts' -delete"],
  [B, B, "find backend/test/public -type f -delete"],
  [Q, B, "find . -name '*.orig' -delete"],
  [Q, B, "find .claude -type f -exec rm {} \\;"],
  [Q, B, "find . -type f -name x -exec truncate -s 0 {} +"],
  [B, B, "find backend/src -exec sh -c 'echo > \"$1\"' _ {} \\;"],
  [A, A, "find . -name '*.md'"],
  [A, A, "find .claude -type f"],
  [A, B, "find . -name '*.md' -exec grep -l foo {} +"],
  [A, B, "find .claude -name '*.md' -exec wc -l {} \\;"],
  [A, B, "find /tmp/x -name '*.log' -delete"],
  [A, B, "find docs -name '*.tmp' -delete"],
  [A, B, "find node_modules -name '*.map' -delete"],
  [A, B, "find . -name '*.sh' -exec bash -n {} \\;"],
  [A, B, "find . -name '*.json' -exec sh -c 'jq . \"$1\" > /dev/null' _ {} \\;"],
  // programs that write
  [Q, B, "ln -sf /tmp/x .claude/settings.json"],
  [Q, B, "ln -s /tmp/hooks .github"],
  [B, B, "ln -s /tmp/a backend/src/a.ts"],
  [Q, B, "cd .claude && ln -s /tmp/settings.json"],
  [Q, B, "rsync -a /tmp/x/ .claude/"],
  [Q, B, "rsync -a /tmp/x/ ."],
  [B, B, "rsync -a --delete /tmp/src/ backend/src/"],
  [Q, B, "rsync -a /tmp/.claude ."],
  [Q, B, "dd if=/tmp/x of=.claude/settings.json"],
  [B, B, "dd if=/dev/zero of=backend/src/a.ts bs=1 count=1"],
  [Q, B, "curl -o .claude/settings.json https://a.b/x"],
  [Q, B, "curl -sSLo ci/x.sh https://a.b/x"],
  [Q, B, "curl -sSL https://a.b/x --output=harness/tiers.yaml"],
  [Q, B, "cd .claude && curl -O https://a.b/settings.json"],
  [Q, B, "curl -O https://a.b/package.json"],
  [Q, B, "curl --output-dir .claude -o x https://a.b/x"],
  [Q, B, "wget -O .claude/settings.json https://a.b/x"],
  [Q, B, "wget -P .claude https://a.b/settings.json"],
  [Q, B, "wget https://a.b/package.json"],
  [Q, B, "tar -xzf /tmp/x.tgz -C .claude"],
  [Q, B, "tar xzf /tmp/x.tgz"],
  [Q, B, "tar -xf /tmp/x.tar --directory=ci"],
  [B, B, "tar -C backend/src -xf /tmp/x.tar"],
  [Q, B, "tar -xzf /tmp/x.tgz package.json"],
  [Q, B, "tar -czf .claude/x.tgz docs"],
  [Q, B, "unzip /tmp/x.zip -d .claude"],
  [Q, B, "unzip -o /tmp/x.zip"],
  [Q, B, "install -m 755 /tmp/x ci/x.sh"],
  [Q, B, "patch .claude/settings.json < /tmp/p"],
  [Q, B, "patch -p1 < /tmp/p.diff"],
  [B, B, "patch -d backend/src < /tmp/p"],
  [Q, B, "git apply /tmp/p.diff"],
  [Q, B, "git am /tmp/p.mbox"],
  [Q, B, "git checkout -- .claude/settings.json"],
  [Q, B, "git restore package.json"],
  [Q, B, "git checkout main -- package.json"],
  [Q, B, "git -C . restore .claude/settings.json"],
  [Q, B, "git diff --output=.claude/x"],
  [Q, B, "git rm package.json"],
  [Q, B, "sort -o .claude/x docs/a"],
  [Q, B, "perl -pi -e 's/a/b/' .claude/settings.json"],
  [B, B, "perl -i -pe 's/a/b/' backend/src/app.ts"],
  [Q, B, "gsed -i 's/a/b/' ci/x.sh"],
  [Q, B, "chmod -R 777 ."],
  [Q, B, "gzip .claude/settings.json"],
  [Q, B, "sudo cp /tmp/x .claude/x"],
  [Q, B, "for f in .claude/a .claude/b; do ln -sf /tmp/x $f; done"],
  [B, B, "for f in backend/src/*.ts; do curl -o \"$f\" https://a.b; done"],
  [Q, B, "pnpm exec prettier --write .claude/settings.json"],
  [B, B, "npx prettier --write backend/src/app.ts"],
  [A, B, "ln -s \"$PWD/.claude\" /tmp/link"],
  [A, B, "rsync -a .claude/ /tmp/backup/"],
  [A, B, "rsync -an /tmp/x/ .claude/"],
  [A, B, "rsync -a /tmp/x/ host:.claude/"],
  [A, A, "tar -tzf x.tgz"],
  [A, A, "tar -czf /tmp/x.tgz .claude"],
  [A, A, "tar -xzf x.tgz -C /tmp/y"],
  [A, A, "tar -xzOf x.tgz package.json"],
  [A, A, "tar czf - docs | wc -c"],
  [A, A, "unzip -l x.zip"],
  [A, A, "curl -s https://a.b/x"],
  [A, A, "curl -sS -o /tmp/x https://a.b/x"],
  [A, A, "curl -s https://a.b/x | jq ."],
  [A, A, "curl -o /dev/null -w '%{http_code}' https://a.b"],
  [A, A, "wget -qO- https://a.b"],
  [A, A, "git diff -- .claude/settings.json"],
  [A, A, "git log --oneline -- .claude"],
  [A, A, "git show HEAD:.claude/settings.json"],
  [A, B, "git apply --check /tmp/p.diff"],
  [A, B, "git apply --stat /tmp/p.diff"],
  [A, B, "git checkout main"],
  [A, B, "git checkout -b x"],
  [A, A, "git status"],
  [A, B, "dd if=.claude/settings.json of=/tmp/x"],
  [A, A, "sort .claude/x"],
  [A, B, "patch --dry-run -p1 < /tmp/p"],
  [A, B, "install -d /tmp/x"],
  // package.json and the other harness files outside a harness folder
  [Q, B, "echo '{}' > package.json"],
  [Q, B, "cp /tmp/package.json ."],
  [Q, B, "cp /tmp/x backend/package.json"],
  [Q, B, "jq '.a=1' package.json > /tmp/y && mv /tmp/y package.json"],
  [Q, B, "sed -i '' 's/a/b/' package.json"],
  [Q, B, "tee package.json < /tmp/x"],
  [Q, B, "rm pnpm-lock.yaml"],
  [Q, B, "echo x >> pnpm-workspace.yaml"],
  [Q, B, "touch backend/vitest.config.ts"],
  [Q, B, "pnpm add zod"],
  [Q, B, "pnpm --filter backend add zod"],
  [Q, B, "npm pkg set scripts.x=y"],
  [A, A, "cat package.json"],
  [A, B, "cat package.json > /tmp/x"],
  [A, A, "jq .scripts package.json"],
  [A, B, "cp package.json /tmp/"],
  [A, B, "git add package.json"],
  [A, B, "pnpm install --frozen-lockfile"],
  [A, B, "pnpm install"],
  [A, A, "npm ci"],
  [A, A, "diff package.json /tmp/package.json"],
  // folders that hold protected ones
  [B, B, "rm -rf backend"],
  [B, B, "rm -rf ."],
  [B, B, "mv frontend /tmp/"],
  [Q, B, "cp -r /tmp/x/. ."],
  [A, B, "rm -rf node_modules"],
  [A, B, "rm -rf backend/dist node_modules/.cache"],
  [A, B, "rm -rf /tmp/x"],
  [A, B, "mkdir -p docs/x"],
  [A, B, "mv docs/a.md docs/b.md"],
  [A, B, "cp docs/a.md docs/b.md"],
  // daily commands
  [A, B, "bash k8s/agents/dispatch.sh t - --title \"x\" --dry-run"],
  [A, A, "bash k8s/agents/collect.sh job --log k8s/agents/logs/x.log"],
  [A, A, "pnpm ci:local"],
  [A, A, "pnpm lint"],
  [A, A, "pnpm --filter backend test"],
  [A, A, "python3 .specify/scripts/spec_check.py --stage spec"],
  [A, A, "python3 -m unittest discover -s .specify/scripts"],
  [A, A, "node .claude/hooks/guard-cases.mjs"],
  [A, B, "echo x > k8s/agents/logs/x.log"],
  [A, B, "git add .claude && git commit -m \"x\""],
  [A, A, "gh pr view 5 --json title"],
  [A, A, "kubectl get pods -A"],
  [A, A, "docker run --rm -v /tmp/a:/w node:22 sh -c 'rm -rf /w/x'"],
  [A, A, "grep -rn \"rm -rf\" .claude k8s"],
  [A, A, "for i in 1 2 3; do echo $i; done"],
  [A, A, "X=$(mktemp -d); curl -o $X/a https://a.b; tar -xf $X/a -C $X"],
  [A, A, "test -f package.json && echo yes"],
  [A, A, "awk '{print $1}' package.json"],
  [A, A, "sed -n 1,5p .claude/settings.json"],
  [A, A, "sed -n '1,/x/p' package.json"],
  [A, B, "python3 - <<'EOF'\nprint(\"it's > fine\")\nEOF"],
  [A, B, "echo $((1<<2)) $((3 > 2))"],
  [A, A, "echo it\\'s fine"],
  // cd and variables
  [A, B, "S=/tmp/zz; mkdir -p $S/ws; cd $S/ws; echo '{}' > package.json"],
  [A, B, "S=/tmp/zz; cd $S/ws && echo '{}' > package.json && pnpm add zod"],
  [A, B, "T=$(mktemp -d /tmp/x.XXXX); git clone -q . $T/c; cd $T/c && git apply $T/p.patch"],
  [A, B, "cd /tmp/other && git apply x.patch"],
  [A, A, "(cd /tmp/zz && tar xzf a.tgz) && ls .claude"],
  [Q, B, "(cd /tmp/zz && ls); curl -o .claude/x https://a.b"],
  [Q, B, "cd /tmp/zz | true; curl -o ci/x https://a.b"],
  [Q, B, "cd backend && git am /tmp/x"],
  [Q, B, "R=$PWD; cp /tmp/x $R/.claude/x"],
  [Q, B, "R=$(pwd); cp /tmp/x \"$R/.claude/x\""],
  [Q, B, "R=.claude; S=$R/hooks; curl -o $S/x https://a.b"],
  [Q, B, "cd \"$(git rev-parse --show-toplevel)\" && ln -s /tmp/x ci/y"],
  [A, B, "S=/tmp/zz; mkdir -p $S/ws/a; cd $S/ws\ncat > package.json <<'E'\n{}\nE"],
  [A, B, "T=$(mktemp -d /tmp/x.XXXX); git clone -q . $T/c; cd $T/c; git apply $T/p.patch"],
  [Q, B, "T=/tmp/zz; cd $T/none; echo x > package.json"],
  // files nobody protects: the main session may, a subagent uses Edit / Write
  [A, B, "ln -s /tmp/x docs/x"],
  [A, B, "curl -o docs/x https://a.b"],
  [A, B, "tar -xzf /tmp/x.tgz -C docs"],
  [A, B, "bash -c 'curl -o docs/x https://a.b'"],
  // code from "$(cat <<EOF)", function, other names of tar
  [Q, B, "bash -c \"$(cat <<'EOF'\nrm .claude/settings.json\nEOF\n)\""],
  [B, B, "bash -c \"$(cat <<'EOF'\nrm backend/src/app.ts\nEOF\n)\""],
  [Q, B, "eval \"$(cat <<'EOF'\ncurl -o ci/x https://a.b\nEOF\n)\""],
  [Q, B, "C=$(cat <<'EOF'\nrm .claude/x\nEOF\n); bash -c \"$C\""],
  [A, B, "bash -c \"$(cat <<'EOF'\nls .claude\nEOF\n)\""],
  [A, A, "gh pr create --body \"$(cat <<'EOF'\nrm .claude/x\nEOF\n)\""],
  [A, B, "M=$(cat <<'EOF'\nrm .claude/x\nEOF\n); echo \"$(echo \"$M\" | wc -l)\"; git commit -m \"$M\""],
  [Q, B, "function f { curl -o .claude/settings.json https://a.b; }; f"],
  [Q, B, "f() { curl -o .claude/settings.json https://a.b; }; f"],
  [A, A, "function f { cat .claude/settings.json; }; f"],
  [Q, B, "gtar -xf /tmp/x.tar -C .claude"],
  [Q, B, "bsdtar -xf /tmp/x.tar -C .claude"],
  [B, B, "gcp /tmp/x backend/src/app.ts"],
  [A, A, "gtar -tf x.tar"],
  [A, A, "bsdtar -xf /tmp/x.tar -C /tmp/y"],
  [Q, B, "cp .claude/x /tmp/"],
  [Q, B, "gcp .claude/x /tmp/"],
  [A, B, "gcp docs/x /tmp/"],
  [A, B, "grm -rf /tmp/x"],
  [Q, B, "grm .claude/x"],
  [Q, B, "gtouch .claude/x"],
  [Q, B, "bash -c \"$(cat<<'EOF'\nrm .claude/x\nEOF\n)\""],
  [A, B, "bash -c \"$(cat<<'EOF'\nls .claude\nEOF\n)\""],
];
writeRows.forEach(([main, sub, command], i) => {
  const name = `Bash ${JSON.stringify(command).slice(1, 90)}`;
  cases.push(["main", "Bash", { command }, main, name]);
  for (const a of main === A ? ["code-writer", SUBAGENTS[1 + (i % 4)]] : SUBAGENTS) cases.push([a, "Bash", { command }, sub, name]);
});
// harness.json missing or invalid: these writes are blocked too
for (const command of ["ln -s /tmp/x docs/x", "curl -o docs/x https://a.b", "bash -c 'tar xzf /tmp/x.tgz'"]) {
  for (const bad of ["missing", "broken-json"]) cases.push(["main", "Bash", { command }, B, `config ${bad}: ${command}`, { root: BAD_ROOTS[bad] }]);
}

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
  ["main", "Bash", { command: "ln -s /tmp/x .Claude/x" }, Q, "main Bash ln into .Claude/"],
  ["main", "Bash", { command: "bash -c 'curl -o Backend/SRC/x.ts https://a.b'" }, B, "main Bash bash -c curl -o Backend/SRC"],
  ["main", "Bash", { command: "cp /tmp/x Package.JSON" }, Q, "main Bash cp Package.JSON"],
];

// One guard process per case, a few at a time: the guard only reads, so the cases do not affect each other
const JOBS = Math.max(2, Math.min(6, os.availableParallelism() - 1));
const guard = (payload, env) =>
  new Promise((resolve) => {
    const c = spawn(process.execPath, [GUARD], { env });
    const r = { status: null, stdout: "", stderr: "" };
    c.stdout.setEncoding("utf8").on("data", (d) => { r.stdout += d; });
    c.stderr.setEncoding("utf8").on("data", (d) => { r.stderr += d; });
    c.stdin.on("error", () => {}); // a guard that ends before reading its input: judged by its exit status
    c.on("error", (e) => resolve({ ...r, stderr: String(e) }));
    c.on("close", (status) => resolve({ ...r, status }));
    c.stdin.end(JSON.stringify(payload));
  });

const run = async (label, extraEnv, withCaseCases) => {
  const all = withCaseCases ? [...cases, ...caseCases] : cases;
  let pass = 0, failN = 0;
  console.log(`\n=== ${label}${withCaseCases ? "" : ` (case-sensitive file system: skipping ${caseCases.length} case-change cases)`}`);
  const results = new Array(all.length);
  let next = 0;
  const worker = async () => {
    while (next < all.length) {
      const i = next++;
      const [agent, tool, input, , , opts = {}] = all[i];
      const projectRoot = opts.root || FAKE;
      const payload = { tool_name: tool, tool_input: input, cwd: projectRoot, ...(agent === "main" ? {} : { agent_type: agent }) };
      results[i] = await guard(payload,
        { ...process.env, GUARD_CASE_INSENSITIVE: "", ...extraEnv, ...(opts.env || {}), CLAUDE_PROJECT_DIR: projectRoot });
    }
  };
  await Promise.all(Array.from({ length: JOBS }, worker));
  for (const [i, [agent, tool, , want, name]] of all.entries()) {
    const r = results[i];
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
  failures += await run("run 1: as is", {}, CASE_INSENSITIVE_FS);
  failures += await run("run 2: GUARD_CASE_INSENSITIVE=1", { GUARD_CASE_INSENSITIVE: "1" }, true);
} finally {
  fs.rmSync(FAKE, { recursive: true, force: true });
  fs.rmSync(OUTSIDE, { recursive: true, force: true });
  fs.rmSync(STATE_TMP, { recursive: true, force: true });
  for (const r of [...Object.values(BAD_ROOTS), PY_ROOT, NO_POD_ROOT, ALT_ROOT, GROUP_ROOT, ESC_ROOT]) fs.rmSync(r, { recursive: true, force: true });
}
console.log(`\n${failures ? `FAILED: ${failures} case(s)` : "ALL PASSED"}`);
process.exit(failures ? 1 : 0);
