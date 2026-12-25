---
description: Change the spec of a feature that is Approved or already Implemented - with Q&A, a new version and its note (Implemented only, the earlier files kept in a snapshot), a review by the spec-reviewer subagent, and approval by the user; then /feature-plan updates the plan.
argument-hint: "<featureName> <description of the change>"
allowed-tools: Read, Write, Edit, Glob, Grep, Agent, AskUserQuestion, Bash(date:*), Bash(mkdir -p .claude/context/features/*), Bash(cp .claude/context/features/*), Bash(rm -r .claude/context/features/*/versions/*)
---

Change the spec of one feature in `.claude/context/features/`. The first word of the
argument is the feature; the rest is the change:

$ARGUMENTS

Folder names, versions and snapshot folders: see `.claude/rules/naming.md`.

## 1. Find the feature

1. If the argument above is empty, or holds only one word (unless that feature's change can
   be resumed, see step 2.2), do nothing else. Tell the user
   that `/feature-change` needs a feature and a change, for example
   `/feature-change product-review reviews can be edited for 24 hours`, and stop.
2. If a folder in `.claude/context/features/` matches the first word exactly (its
   `featureName` or its full folder name), use it.
3. Otherwise, if some folders have a name close to it (a few letters different, or
   containing it), ask with AskUserQuestion which one is meant, offering those folders.
4. Otherwise, list the folders in `.claude/context/features/` and stop.

## 2. Check the inputs

1. If `.claude/context/constitution/` does not hold `mission.md`, `techstack.md`, and
   `roadmap.md`, tell the user to run `/onboard` first, and stop.
2. Read the **Status** of `spec.md`:
   - `Implemented` — a **versioned change**: the change gets a new version and the files
     of the current version are kept in a snapshot;
   - `Approved` — an **unversioned change**: the version stays; keep the current content of
     `spec.md` and `plan.md` (if any) in mind, to restore it on Cancel;
   - `Draft` or `In review`, and the folder has a `plan.md` or a folder in `versions/` — an
     **interrupted change**, which is resumed: read (step 3); if the argument gives a change,
     ask only what it needs (second point of step 4) and apply it as steps 6.2 and 6.3 say,
     adding its IDs to the last **Version history** row if that row is for the interrupted
     change; then go on from step 7. Do not ask for a version and write no snapshot;
   - any other status — tell the user to finish the spec with `/feature` first, and stop.

## 3. Read

Read `spec.md`, `plan.md` and `tasks.md` if there are any, the three constitution files,
every file in `docs/requirements/` except `README.md` (if there are any), the spec
template, and `.claude/rules/naming.md`.

## 4. Q&A

Ask with AskUserQuestion (several calls if there are more than 4 questions):

- for a versioned change only: **major** or **minor**, as `rules/naming.md` defines it.
  Propose one, with the reason (which earlier behaviour or contract changes, if any), and
  the resulting version; propose the **Note** for the Version history row (what changes and
  why, one or two sentences). The user confirms or corrects both;
- every point the change needs that the description, the spec, the requirements, and the
  constitution do not answer (scope, roles, limits, formats, error behaviour, what happens
  to existing data). Offer the options you see instead of choosing one yourself.

## 5. Snapshot (versioned change only)

Copy `spec.md`, and `plan.md`, `tasks.md`, `verify.md` if they exist, unchanged into
`versions/v<current version>/` in the feature folder. A spec with no **Version** line is
version `1.0`. If that snapshot folder already exists, tell the user and stop.

## 6. Change the spec

1. Edit `spec.md`: set **Status** to `Draft`. For a versioned change, set **Version** to the
   new version in the same edit (`hooks/log-feature.sh` reads both together) and add a row to **Version history** (Version, today's date, Note, Changed
   IDs). A spec with no **Version** line or **Version history** section gets them as the
   template has them, with the row `1.0` for the earlier version first.
2. Change only what the change needs. Keep existing IDs; a new US, FR, NFR, AC or OQ takes
   the next free number; a removed one keeps its ID with "Removed in <version>" instead of
   being renumbered.
3. Use only facts from the description, the answers, the spec, the requirements, and the
   constitution. Whatever is still unresolved becomes a row OQ-n in **Open questions**.
   Every FR is still covered by at least one AC.
4. For an unversioned change, the IDs it changes are written in the report only (step 9).

## 7. Review

1. Set **Status** to `In review`.
2. Invoke the `spec-reviewer` subagent with the path of `spec.md`.
3. Fix each finding in `spec.md`. When a fix needs a decision from the user, ask with
   AskUserQuestion; a finding the user leaves open becomes a row OQ-n.

## 8. Approval

Show the user a short summary: the version (old → new, or unchanged), the Note, the
changed IDs, the open OQs, and the findings you fixed. Then ask with AskUserQuestion:

- **Approve** — set **Status** to `Approved`. If the folder has a `plan.md`, set its
  **Status** to `Draft`, so that `/feature-plan` updates it for the change. Go to step 9;
- **Revise** — ask what to change, edit `spec.md`, run step 7 again, and ask for approval
  again;
- **Cancel** — for a versioned change, copy the files of `versions/v<earlier version>/`
  back into the feature folder, then delete that snapshot folder with `rm -r` as a Bash
  command of its own (`hooks/log-feature.sh` only sees a command that starts with `rm`); for
  an unversioned change, write back the content kept in step 2; for a resumed change, restore
  and delete nothing: tell the user the spec keeps its current status, which snapshot folders
  exist, and that git may hold the earlier spec. Stop.

## 9. Report

Tell the user: the path of `spec.md`, its version and status, the changed IDs, the
snapshot folder (if any), the open questions still open, and the next step:
`/feature-plan <featureName>` to update the plan and tasks for the change, then
`/feature-implement <featureName>`.
