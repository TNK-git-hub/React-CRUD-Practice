# Feature Tasks: <!-- Feature name, as in spec.md -->

**Plan:** <!-- Path of the plan.md these tasks belong to; its Status applies to this file too -->

## Tasks
<!-- One row per task, IDs T-1, T-2, ... in the order they must run.
     Strict TDD: every coder task comes after the test-writer task that writes its tests;
     the test-writer task is done when its new or changed tests run and FAIL for the expected
     reason (a task that only removes tests: when the tests left PASS), the coder task when
     those tests PASS. The coder never changes a test. Each test's name starts
     with the ID of the AC it proves (e.g. "AC-3: ...").
     Setup task: a coder task with Refs = setup builds the project skeleton or tooling (e.g.
     the first feature of a greenfield project); it needs no test-writer task before it, and
     its Done when is a command of techstack.md → Tooling that runs.
     Agent = test-writer | coder.
     Refs = the FR, NFR, AC (and US) of spec.md the task serves, or "setup".
     Files = the only files the task may create or change.
     Depends = task IDs that must be Done first, or "none".
     Parallel = yes if it can run at the same time as other tasks (no shared Files), else no.
     Done when = the check that proves the task is done.
     Version = the spec Version in which the task was added or last changed.
     Status = Todo | Done; always Todo when /feature-plan adds or changes a task (a delta
     update after /feature-change keeps the other tasks as they are); only
     /feature-implement sets it to Done (the agents never change it). -->

| ID | Agent | Goal | Refs | Files | Depends | Parallel | Done when | Version | Status |
|----|-------|------|------|-------|---------|----------|-----------|---------|--------|
