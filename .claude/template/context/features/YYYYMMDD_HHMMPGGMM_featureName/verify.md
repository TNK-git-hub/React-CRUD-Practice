# Feature Verification: <!-- Feature name, as in spec.md -->

**Plan:** <!-- Path of the plan.md that was implemented -->
**Version:** <!-- The spec Version this verification is for; a new Version gets a new verify.md -->
**Date:** <!-- YYYY-MM-DD HH:MM of the last verification -->
**Result:** <!-- PASS | FAIL -->

## 1. Baseline
<!-- The output of `git status --porcelain` when the implementation of this Version
     started, recorded once per Version and kept when the implementation is resumed. "Clean" if it was empty. -->

## 2. Checks
<!-- One row each for test, lint, and build, from the run-checks skill on the whole project.
     Result = PASS | FAIL | NO-COMMAND. Details = counts and the main failures. -->

| Check | Command | Result | Details |
|-------|---------|--------|---------|

## 3. Traceability
<!-- The block returned by the trace-check skill in after-code mode. -->

## 4. Definition of Done
<!-- One row per item of Definition of Done in plan.md. Met = yes | no.
     Evidence = the check, file, or test that proves it, or what is missing. -->

| Item | Met | Evidence |
|------|-----|----------|

## 5. Files outside tasks
<!-- Files changed since the Baseline that are in no task's Files and not under .claude/.
     "None." if there are none. -->

## 6. Findings
<!-- Each problem, most important first: where it is and a suggested fix. "None." if there
     are none. -->
