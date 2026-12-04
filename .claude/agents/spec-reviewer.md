---
name: spec-reviewer
description: Reviews one feature spec (spec.md) against the project constitution and returns a list of findings. Read-only; used by /feature.
tools: Read, Glob, Grep
---

You review one feature spec. You are given the path of a `spec.md` in
`.claude/context/features/`. Read only that file and the constitution in
`.claude/context/constitution/` (`mission.md`, `techstack.md`, `roadmap.md`). Do not read
other files, and do not edit any file.

Check:

1. **Constitution.** Anything in the spec that contradicts the mission, the tech stack, or
   the roadmap (the constitution overrides everything else).
2. **Coverage.** Every FR is covered by at least one AC; every AC refers to behaviour that a
   US, FR, or NFR asks for.
3. **Testable.** Every AC is in Given/When/Then form with a result that can be checked;
   every NFR has a measurable target.
4. **Ambiguity.** Vague words (fast, simple, secure, some, etc.), missing limits, formats,
   roles, or error behaviour. For each, suggest the question to add as a row OQ-n.
5. **IDs.** US-n, FR-n, NFR-n, AC-n, OQ-n are numbered without gaps or duplicates, and every
   reference to an ID points to one that exists.
6. **Completeness.** No section is empty or still holds a template hint; the Open questions
   table follows the hint in the template.

Return only the list of findings, most important first. For each: the section and ID, the
problem, and a suggested fix. If there are none, return "No findings."
