---
name: codebase-scan
description: Scan an existing (brownfield) project's code, whatever its language or stack, and return a fixed-format summary to the caller - stack, build/test/lint/format commands (also how to test one file, and lint/format in check-only form), main modules, entry points. Used by /onboard (whole project) and /feature-plan (a scope given by keywords and modules). Writes no file and runs no project command.
user-invocable: false
allowed-tools: Read, Glob, Grep, Bash(git ls-files:*)
---

Scan the project code and return what you found to the command that called you. Write no
file.

The caller may give a **scope**: keywords and module names (e.g. from a feature spec).
Without a scope, scan the whole project (as `/onboard` does).

Use only facts found in the files; when something is not there, write "Not found" instead
of guessing.

The harness files are `.claude/` (including `.claude/README.md`) and `docs/`; they are not
project code. Every other file is.

## 1. List the files

List the project files with `git ls-files` and `git ls-files --others --exclude-standard`
(untracked files), leaving out the harness files. Skip:

- generated or third-party files: dependency folders, build output, vendored libraries,
  lock files, and binaries;
- `.env` and every `.env.*` file except `.env.example` (never read them).

## 2. Read

- **No scope:** read all of the remaining project files.
- **Scope:** read the remaining files whose path or content matches a keyword or module of
  the scope; then, one level out, the files they import and the files that import them;
  plus the manifest and build files and the existing tests of those files.

## 3. Find

1. **Stack.** Languages, frameworks, and libraries with their versions, from the manifest
   and build files of any ecosystem (e.g. `package.json`, `pyproject.toml`,
   `requirements.txt`, `go.mod`, `pom.xml`, `build.gradle`, `*.csproj`, `Cargo.toml`,
   `Gemfile`, `composer.json`), and from the code itself when no manifest says it.
2. **Data storage and infrastructure.** Databases, caches, file storage, container and
   deployment files (e.g. `Dockerfile`, compose files, CI configuration).
3. **Commands.** The commands to build, test, lint, and format, each with the file and
   place it was found in (e.g. `package.json` → `scripts.test`, `Makefile` → `test`, a CI
   step); also how to run the tests of one file (Purpose `test one file`), and lint and
   format in their check-only form (no option that changes files, such as `--write` or
   `--fix`) when the project has one. Do not run them: running a project command can have
   side effects.
4. **Modules.** The main modules or folders and what each one does, in one line each.
5. **Entry points.** Where the program starts or is called from (main files, servers,
   CLI commands, handlers, exported packages).

## 4. Return

Return exactly these sections, in this order:

```
## Files
- Scope: <"whole project", or the keywords and modules given>.
- Read: <count> files. Skipped: <kinds of files skipped>.

## Stack
- <language / framework / library> <version> — <file it was found in>

## Data storage and infrastructure
- <item> — <file it was found in>

## Commands
| Purpose | Command | Found in |
| --- | --- | --- |

## Modules
- `<path>` — <what it does>

## Entry points
- `<path>` — <what starts or calls it>

## Not found
- <what was looked for and not found>
```

Write "Not found" in place of a section that has no item, and list it under **Not found**.
