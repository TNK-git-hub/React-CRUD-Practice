---
description: Write the technical plan (plan.md) and task list (tasks.md) of a feature whose spec is Approved, with Q&A, a review by the plan-reviewer subagent, and approval by the user.
argument-hint: "<featureName or feature folder name>"
allowed-tools: Read, Write, Edit, Glob, Grep, Agent, Skill, AskUserQuestion, Bash(date:*), Bash(rm .claude/context/features/*/plan.md .claude/context/features/*/tasks.md)
---

Write the plan of one feature in its folder in `.claude/context/features/`, from the
templates `.claude/template/context/features/YYYYMMDD_HHMMPGGMM_featureName/plan.md` and
`tasks.md`. The feature is:

$ARGUMENTS

## 1. Check the inputs

1. If `.claude/context/constitution/` does not hold `mission.md`, `techstack.md`, and
   `roadmap.md`, tell the user to run `/onboard` first, and stop.
2. Find the feature folder (folder names: see `.claude/rules/naming.md`):
   - if the argument above is not empty: if a folder in `.claude/context/features/`
     matches it exactly (its `featureName` or its full folder name), use it; if several
     match exactly, ask with AskUserQuestion which one is meant, offering those folders;
     otherwise, if some folders have a name close to it (a few letters different, or
     containing it), ask with AskUserQuestion which one is meant, offering those folders;
     otherwise, list the folders in `.claude/context/features/` and stop;
   - if the argument is empty, list the folders whose `spec.md` has **Status** `Approved`
     and that have no `plan.md` or a `plan.md` with **Status** `Draft`, and ask the user to pick one with AskUserQuestion; if
     there are none, tell the user and stop.
3. If the folder's `spec.md` **Status** is `Implemented`, tell the user the feature is
   already implemented, with the path of its `verify.md`, that `/feature-change` changes
   it, and stop. If it is any other
   status but `Approved`, tell the user to finish it first, with `/feature`, or with
   `/feature-change` if a change to it was interrupted, and stop.
4. If the folder already holds `plan.md` or `tasks.md`, keep the current content of both
   files in mind, to restore it on Cancel (step 7). Then:
   - if the spec was changed by `/feature-change` since the plan was written (its
     **Version** differs from the plan's **Version**, or the plan's **Status** is `Draft`
     and its tasks have `Done` rows), this is a **delta update** (step 5.5);
   - otherwise ask with AskUserQuestion whether to overwrite them, update them, or stop.

## 2. Read

Read the folder's `spec.md`, the three constitution files, and the two templates.

For a brownfield project (`mission.md` → **Kind of project**), use the `codebase-scan`
skill with a scope: the keywords and modules named in the spec. Its result gives the
files and modules for **Scope of change** and the existing tests and commands.

## 3. Open questions of the spec

For each row of the spec's **Open questions** with Status `Open`, ask the user with
AskUserQuestion (a few at a time), offering the options you see:

- answered: in `spec.md`, set the row to `Resolved`, write the answer and the section
  updated in **Answer**, and update that section; the spec stays `Approved`;
- left open: it becomes an entry under **Assumptions** in `plan.md`, with the answer the
  plan assumes.

## 4. Q&A

Ask with AskUserQuestion (several calls if there are more than 4 questions):

- the plan's **Owner**: propose the spec's Owner;
- every technical point the spec, the constitution, and the code do not answer
  (approach, contracts, test levels, data, rollback). Offer the options you see instead of
  choosing one yourself.

## 5. Write the plan

1. Write `plan.md` and `tasks.md` in the feature folder from the templates: keep their
   headings and their order, replace each hint with the content, and fill the tables as
   the hint above them says. In `plan.md`, **Created** is today's date, **Status** is
   `Draft`, and **Spec** is the path of `spec.md`. In `tasks.md`, **Plan** is the path of
   `plan.md`.
2. Use only facts from the spec, the answers, the constitution, and the code. Do not
   invent them.
3. Follow strict TDD in `tasks.md`, as its hint says: every `coder` task comes after the
   `test-writer` task that writes its tests (except a setup task, Refs = `setup`, as the hint
   says), and every task's Status is `Todo` (in a delta update: every new or changed task).
4. Every AC has a row in **Test strategy**; every US, FR, and NFR has a row in
   **Traceability**, except the IDs marked "Removed in <version>".
5. **Version** in `plan.md` is the spec's **Version**; the **Version** column of each new
   or changed task is that version too. For a delta update, change only what the changed
   IDs need (the last row of the spec's **Version history**, or for a change that kept the
   version, the sections that differ from the plan): update the plan's sections; add new
   tasks as `Todo`; set an existing task whose Goal, Refs, Files, or Done when changes back
   to `Todo`; keep the other tasks, `Done` ones included, as they are. For IDs that were
   removed, add "Removed in <version>" to the Goal of their tasks (Status unchanged) and add
   new tasks, in strict TDD order, that remove or change their tests and code. Keep
   **Created**.

## 6. Review

1. Set **Status** in `plan.md` to `In review`.
2. Invoke the `plan-reviewer` subagent with the path of the feature folder. It reads only
   the spec, the plan, the tasks, and the constitution, and returns a list of findings.
3. Fix each finding in `plan.md` or `tasks.md`. When a fix needs a decision from the user,
   ask with AskUserQuestion; a point the user leaves open becomes an entry under
   **Assumptions**.

## 7. Approval

Show the user a short summary (counts of tasks by agent, test files, assumptions) and the
findings you fixed, then ask with AskUserQuestion:

- **Approve** — set **Status** in `plan.md` to `Approved` and go to step 8;
- **Revise** — ask what to change, edit the files, run step 6 again, and ask for approval
  again;
- **Cancel** — if the plan was created in this run, delete `plan.md` and `tasks.md`; if
  it overwrote or updated an existing plan, write back the content kept in step 1.4. The
  edits to `spec.md` from step 3 stay. Stop.

## 8. Report

Tell the user: the paths of `plan.md` and `tasks.md`, the plan's status, the number of
tasks per agent, the open questions of the spec you resolved, and the assumptions.
