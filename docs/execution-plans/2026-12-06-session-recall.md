---
status: completed
---

# Measuring recall of past decisions in Claude Code

[Approved brief](../briefs/2026-12-06-session-recall.md)

The experiment changes the evidence a fresh session can find through an on-demand tool and measures the answer a maintainer receives. It requires a substantial delivery path because it introduces persistent local data and changes what the client can retrieve. The kit lead owns the experiment, evidence isolation and recommendation. Each milestone depends on independent approval of the preceding result.

## 1. Freeze the corpus, questions and scoring

Pin the v9 repository revision, installed workflow, native client version, model, settings and evidence cutoff. Verify native access and project attribution before collecting material. Use a private, permission-restricted directory outside the checkout for immutable inputs, a source manifest and the separate evaluation key. Admit project documentation and attributable session records readable by the intended user. Record exclusions, missing history and source dates. A directory name alone is insufficient proof of a session's project. Exclude credentials and material outside the authorized native-client boundary.

Prepare twenty questions with sixteen answerable cases and four cases with insufficient evidence in the frozen corpus. Cover exact terms, paraphrases, rejected alternatives, corrections and decisions superseded by later evidence. For each answerable item record acceptable meanings, the contemporaneous rationale, applicable correction or time and supporting passage locations. For abstentions record why the available material cannot settle the question. Inspect the complete relevant sources before labeling absence. Freeze the question order, rubric, adoption rule and file digests before running either condition.

Score each question as fully correct only when all applicable fields agree in meaning and the cited passage supports them. Count each field separately to explain partial answers. A justified abstention earns full credit on an insufficient-evidence item. Have an assessor judge anonymized answers against the frozen key without condition labels and retain adjudications. Recommend the search for this configuration only with at least three net additional fully correct answers out of twenty, no new unsupported definitive answer or reliance on a superseded decision, and successful isolation checks. Record regressions and observable latency, query count and context cost for both arms. These thresholds guide a local adoption decision.

**Review evidence.** Verify twenty distinct prompts, category coverage, valid passage references, the absence investigations and recoverable frozen inputs. Establish that each run environment can access the frozen sources while the key, grader notes and prior answers are inaccessible. If the corpus cannot support the set or the native client cannot run, record the missing evidence and scope of any feasible conclusion.

## 2. Measure the installed workflow

Use the normal native Claude Code interface with the installed v9 orientation. Run one fresh session per question, using the same fixed neutral question format. Give each run the ordinary project tools and access to the frozen sources after orientation. Use isolated evaluation accounts or filesystem views that preserve the recorded client configuration. Keep each run's generated session files, answers and tool traces private and outside every subsequent run's view. Check this separation through the actual runtime's available tools. Save the environment manifest and record interruptions as missing observations. Complete a comparable pair before counting an item.

**Review evidence.** Reconcile twenty prompts to twenty independent baseline session IDs and private responses. Verify the starting revision and source digests, including after the last run. Confirm that ordinary startup did not preload historical bodies. Seal the responses until both arms are complete to prevent tuning search on baseline mistakes.

## 3. Add project-scoped search and repeat

Build a disposable SQLite FTS5 index from the frozen allowlist. Keep a project identifier, source digest, passage locator, timestamp where available, role and original ordering. Return readable surrounding text and a reference the maintainer can open. Surface unavailable sources and stale or ambiguous references. Reuse the Claude transcript-location conventions in `claude/supervision/transport.py` where applicable. Keep the experiment independent of the supervision service. Use the existing Claude skill layout under `claude/skills/` to expose a thin on-demand entry point in the experimental client. Stage it only in the treatment configuration. The unchanged startup path supplies both arms' orientation.

Verify an exact identifier lookup and follow its citation to the original passage in the native client. Check an obsolete decision alongside its later correction. Exercise an empty result and confirm that unrelated-project, evaluation and private key material cannot be returned or reached through a symlink. Verify isolated temporary directories, sidecar files and cache permissions. Use separate synthetic probes for development, keeping scored prompts and answers out of tuning.

Repeat the baseline protocol with the same prompts, frozen sources, model and settings. The treatment adds the recall entry point and its short on-demand usage guidance. Leave the choice to invoke it to the agent. Record non-invocations as observed behavior. Keep the returned passages and the final answer together for grading.

**Review evidence.** Produce twenty matched native-session pairs and an environment comparison identifying the treatment difference. Record exposure, isolation and citation checks. If configuration changes make results incomparable, rerun affected pairs under matched conditions or mark the comparison inconclusive.

## 4. Grade the pairs and decide

Apply the frozen rubric, then reveal conditions. Report paired gains, losses and ties, component scores, abstentions, unsupported claims and the observed cost of each condition. Keep a private ledger linking each score to its answer and evidence. For each failure inspect source availability, queries, returned or read passages, and answer. Distinguish missing evidence, missed retrieval and incorrect interpretation. Record unknown causes when the observations cannot discriminate. A missing passage alone cannot establish that compaction destroyed it.

Publish only generic derived findings and explicitly shareable examples. Provide a replay recipe with the same isolation, source manifest and scoring method. Apply the adoption rule as written. Propose a separate capture experiment only if evidence shows material was lost before closure. Use evidenced current-state interpretation failures to assess active-context changes, and measured per-operation context cost to assess doc-end simplification. Each follow-up requires its own comparison.

**Review evidence and rollback.** Independently reproduce the paired totals and adoption decision from the private ledger. Trace disputed grades to their source and verify the public report against the privacy boundary. Disable the treatment entry point and replay the baseline startup path. Dispose of the derived index and temporary run views independently of original evidence. Retain the protected replay inputs and scoring outputs under the maintainer's local retention settings.

## Limits

The result applies to this corpus, model, client and configuration. It measures access to existing records. It cannot alone establish the benefit of new capture hooks, a different snapshot format, a shorter closure procedure, another runtime or unseen questions.

## Delivery closure

After the milestone 4 review, the lead runs doc-end, reconciles the affected documentation, obtains the doc-critic verdict and runs the completion check. A fresh final reviewer then checks the native maintainer path, all milestone verdicts, the recommendation and the documentation closure. Finalize the baseline only after approval.

## Execution evidence

The frozen inputs at revision `e7af0d0` contain 109 search sources and twenty questions. Sixteen questions have documented answers and four test whether the agent recognizes an explicit evidence limit. Native transcript coverage is a purposive sample of five operator messages from one project session. Public project documentation provides the broader history. The private key, source manifest and rubric are bound by the SHA-256 digest `918782046b6035ded0d8c1c979d588e03005cb58316ab3f6f7c30ea2755ba1e5` of the freeze file.

Claude Code 2.1.323 completed installed v9 startup in a disposable Docker filesystem. The probe read a visible random value and confirmed the host canary was absent. Fourteen verified external link targets have existence-only, unreadable file views so the link checker can validate them without admitting their contents. Both arms use the same read-only sources, native model and read tools. The answer key and earlier runs are outside the container. Only the native client container receives its usual login file. Restricted file tools deny reads outside the workspace. Its project-shell tool runs in a separate container without network or credentials. In the isolation probe, the client loaded the installed startup workflow through an explicit plugin and answered both turns.

The baseline produced twenty successful question responses in twenty distinct native sessions. Each included a separate startup turn. A private operational audit retains the session identifiers, startup tool invocations, input and output usage and response digests. Source digests still matched after the last run. Answers remain sealed through treatment development.

The disposable FTS5 index has 2,560 passages from 109 digest-verified sources. A native unscored lookup returned five passages for a profile key, followed the citation into the contract and returned zero hits for an invented identifier. Four CLI regression groups cover revision and citation behavior, private publication, stale sources, path restrictions and session identity. The treatment produced twenty matched native responses with identical frozen input digests. The CLI, index and skill hashes matched their pre-run values.

The blinded assessment yields 17/20 fully correct answers in each arm. Two questions improve, two regress and sixteen tie. Search introduces one unsupported definitive claim and one reliance on a superseded decision. It fails the preregistered adoption rule. The [experiment report](../session-recall.md) records component scores, costs, privacy boundaries and replay commands. Removing the treatment bundle restores baseline startup; a native probe verifies this and the authentication boundary. A fresh index build from frozen inputs matches the measured database byte for byte.

Private tool-result references explain all six incomplete responses. Five omit or contradict retrieved evidence. One relies on an earlier decision after missing the recorded correction. Each required source existed. The retired index has been disposed of after the successful rebuild check. Retain the baseline workflow for this configuration.
