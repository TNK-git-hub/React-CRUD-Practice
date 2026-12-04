# Feature Tasks: <!-- Feature name, as in spec.md -->

**Plan:** <!-- Path of the plan.md these tasks belong to; its Status applies to this file too -->

## Tasks
<!-- One row per task, IDs T-1, T-2, ... in the order they must run.
     Strict TDD: every coder task comes after the test-writer task that writes its tests;
     the test-writer task is done when its tests run and FAIL for the expected reason, the
     coder task when those tests PASS. The coder never changes a test.
     Agent = test-writer | coder.
     Refs = the FR, NFR, AC (and US) of spec.md the task serves.
     Files = the only files the task may create or change.
     Depends = task IDs that must be Done first, or "none".
     Parallel = yes if it can run at the same time as other tasks (no shared Files), else no.
     Done when = the check that proves the task is done.
     Status = Todo | Done; always Todo when /feature-plan writes it. -->

| ID | Agent | Goal | Refs | Files | Depends | Parallel | Done when | Status |
|----|-------|------|------|-------|---------|----------|-----------|--------|
