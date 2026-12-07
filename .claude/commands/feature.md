---
description: Write the spec of a new feature from the template, with Q&A, a review by the spec-reviewer subagent, and approval by the user.
argument-hint: "<feature description>"
allowed-tools: Read, Write, Edit, Glob, Grep, Agent, AskUserQuestion, Bash(date:*), Bash(rm -r .claude/context/features/*)
---

Write the spec of a new feature in `.claude/context/features/` from the template
`.claude/template/context/features/YYYYMMDD_HHMMPGGMM_featureName/spec.md`. The feature is:

$ARGUMENTS

## 1. Check the inputs

1. If the argument above is empty, do nothing else. Tell the user that `/feature` needs a
   description, for example `/feature users can export their orders as CSV`, and stop.
2. If `.claude/context/constitution/` does not hold `mission.md`, `techstack.md`, and
   `roadmap.md`, tell the user to run `/onboard` first, and stop.

## 2. Read

Read the three constitution files, every file in `docs/requirements/` except `README.md`
(if there are any), the spec template, and `.claude/rules/naming.md`.

## 3. Q&A

Ask with AskUserQuestion (several calls if there are more than 4 questions):

- the feature's short name (`featureName`): propose one or two from the description, as
  `rules/naming.md` defines. A proposed name must not be the `featureName` of a folder in
  `.claude/context/features/` or `.claude/archive/features/`; if it is, propose another
  (`change-summary/features.jsonl` tells features apart by this name alone);
- the spec's **Owner**;
- every point the spec needs that the description, the requirements, and the constitution
  do not answer (scope, roles, limits, formats, error behaviour). Offer the options you see
  instead of choosing one yourself.

## 4. Write the spec

1. Name the folder `.claude/context/features/<ts>_<featureName>/` as `rules/naming.md`
   defines, and write `spec.md` in it from the template: keep its headings and their
   order, replace each hint with the content, and fill the tables as the hint above them
   says. **Created** is today's date; **Status** is `Draft`; **Version** is `1.0`, with
   its row in **Version history** (Note: the first version; Changed IDs: all).
2. Use only facts from the description, the answers, the requirements, and the
   constitution. Do not invent them. Whatever is still unresolved becomes a row OQ-n
   in **Open questions**.
3. Every FR is covered by at least one AC.

## 5. Review

1. Set **Status** to `In review`.
2. Invoke the `spec-reviewer` subagent with the path of `spec.md`. It reads only the spec
   and the constitution and returns a list of findings.
3. Fix each finding in `spec.md`. When a fix needs a decision from the user, ask with
   AskUserQuestion; a finding the user leaves open becomes a row OQ-n.

## 6. Approval

Show the user a short summary of the spec (counts of US, FR, NFR, AC, open OQ) and the
findings you fixed, then ask with AskUserQuestion:

- **Approve** — set **Status** to `Approved` and go to step 7;
- **Revise** — ask what to change, edit `spec.md`, run step 5 again, and ask for approval
  again;
- **Cancel** — delete the feature folder created in step 4, and stop.

## 7. Report

Tell the user: the path of `spec.md`, its status, and the open questions still open.
