# Feature Spec: <!-- Feature name -->

**Status:** <!-- Draft | In review | Approved | Implemented -->
**Owner:** <!-- Person or team responsible for this spec -->
**Created:** <!-- YYYY-MM-DD; matches the YYYYMMDD in the folder name -->
**Version:** <!-- major.minor (see .claude/rules/naming.md); 1.0 for a new feature; raised only by /feature-change on an Implemented feature -->

## 1. Context
<!-- The current situation and the problem this feature solves. Why is it needed now? -->

## 2. Goals
<!-- What the feature must achieve, as a short bullet list of outcomes. -->

## 3. Non-goals
<!-- What this feature will not do (including work left for a later feature), so the scope stays clear. -->

## 4. User Stories
<!-- One line per story, numbered US-1, US-2, ...
     Format: **US-n:** As a <role>, I want <capability>, so that <benefit>. -->

## 5. Functional Requirements
<!-- What the system must do, numbered FR-1, FR-2, ...
     Each requirement is concrete and testable: inputs, outputs, status codes, formats, limits.
     Use tables or code blocks for exact values (e.g. limits per plan, response bodies). -->

## 6. Non-functional Requirements
<!-- Quality constraints, numbered NFR-1, NFR-2, ...
     e.g. performance (with a measurable target such as p95 latency), scalability, availability,
     security, behaviour when a dependency fails. -->

## 7. Acceptance Criteria (Given / When / Then)
<!-- Checks that prove the feature is done, numbered AC-1, AC-2, ...
     Format: **AC-n:** Given <starting state>, When <action>, Then <expected result>.
     Every FR should be covered by at least one AC. -->

## 8. Edge cases
<!-- Unusual or boundary situations and the expected behaviour for each
     (e.g. concurrency, clock skew, state changing mid-operation, invalid input). -->

## 9. Open questions
<!-- One row per question not resolved yet, IDs OQ-1, OQ-2, ...
     Affects = the US/FR/NFR/AC or section the answer would change.
     Status = Open | Resolved. A resolved row stays in the table: Answer holds the answer
     and the section that was updated.
     If there has never been an open question, write "None." instead of the table. -->

| ID | Question | Affects | Status | Answer |
|----|----------|---------|--------|--------|

## 10. Version history
<!-- One row per version, oldest first; /feature writes the row 1.0, /feature-change adds a
     row each time it raises the version.
     Date = YYYY-MM-DD the version was opened. Note = what changed and why, in one or two
     sentences. Changed IDs = the US/FR/NFR/AC added, changed, or removed in this version
     ("all" for 1.0). The files of the earlier version are kept in versions/v<version>/. -->

| Version | Date | Note | Changed IDs |
|---------|------|------|-------------|
