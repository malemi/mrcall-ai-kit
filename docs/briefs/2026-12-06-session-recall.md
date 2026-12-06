# Can a fresh session recover an earlier decision?

A maintainer asks why the team rejected an approach several sessions ago. A useful answer identifies the decision, explains its recorded reason, cites the passage and recognizes any later correction. The current startup check counts documents and verifies their structure. Its result tells us little about that answer.

## Delivery outcome

The assistant did not carry the original memory-improvement task through. It narrowed the work to a recall benchmark and a search prototype. The benchmark is complete and the prototype remains outside the default workflow. The work did not add capture of operator corrections during a session, rewrite the active-context snapshot into verifiable facts, or simplify doc-end. The [experiment report](../session-recall.md) records the narrower result.

## Objective and scope

Measure recall through the maintainer's normal Claude Code interface in a v9 repository. First measure the installed workflow. Then repeat with a project-scoped, local full-text search over the same existing evidence. The decision at the end is whether search earns its place and which remaining failures, if any, justify changing how the kit records information.

Use the current startup index, briefs, execution plans, archive and available project session records as sources. Respect the startup read boundary. Recall happens on demand, after orientation. Evaluate a SQLite FTS5 index and a thin recall entry point as the first intervention. Retain the source location, chronology and enough surrounding context to interpret each hit. Reuse existing kit support for identifying sessions and locating history where it fits.

## Evidence required

- Freeze twenty questions, their answer key and the evidence cutoff before the first run. Include exact terms, paraphrases, rejected alternatives, operator corrections, superseded decisions and questions with insufficient evidence. Use known answers grounded in earlier work. Record how source availability and genuine absences were established.
- Run the same questions in fresh, independent native sessions for each condition. Keep model, settings, project state, prompts and accessible history comparable. Keep keys, evaluation transcripts and previous answers outside retrieval. A direct database query cannot establish whether the agent gives a useful answer.
- Score the decision, recorded rationale, applicable time or correction, and source support. Credit justified abstention. Report paired outcomes and concrete regressions, with query or context cost where observable. Predeclare the scoring and adoption rule before seeing answers.
- Diagnose failures from evidence. Distinguish an unrecorded or unavailable fact, a stored passage the agent failed to retrieve, and a retrieved passage it interpreted incorrectly. Preserve uncertainty when the available evidence cannot distinguish them.
- Deliver a repeatable assessment and a recommendation, including a negative result if warranted. Twenty questions characterize this project and configuration. Future changes can replay them, with fresh questions needed to check generalization.

## Constraints and later decisions

Keep raw histories, indexes, answer keys and native run outputs local, outside the public worktree. Index only sources attributable to the selected project. Respect source access restrictions and the native client's data boundary. Public artifacts may contain only generic derived findings and explicitly shareable examples.

Turn-time capture is a subsequent decision if the diagnosis shows loss before closure. Evaluate the need for exact operator corrections and source references before choosing hooks or a record format. If current-state facts exist but cannot be used, assess a focused change to active-context. If workflow instructions consume material context, measure cost by operation before simplifying doc-end. Each is a separate intervention with its own before/after comparison. No particular file-size target or hook is an acceptance condition for this experiment.

The working assumption is that enough attributable history and the native client are available locally. Check both before promising a benchmark result. Record any corpus or runtime limitation and the conclusion it prevents.
