/**
 * mrcall-ai-kit memory plugin for OpenCode 2 (Promise plugin API; no `effect` import needed for
 * this plugin's own logic — `ctx.session.hook` and `ctx.event.subscribe` both accept the plain
 * async-function/async-iterable shapes the Promise API defines, confirmed against the installed
 * 2.0.32 source).
 *
 * Two jobs, each against the design contract's M2 OpenCode section:
 *
 * 1. Import at turn end. `session.execution.succeeded`, `.failed` and `.interrupted` are the
 *    only turn-end signals this version offers (no session-end event, and the turn-end hook
 *    exists only from 2.2.1); on each, this calls the kit's own idempotent importer for that one
 *    session. The call is fire-and-forget: nothing here blocks the model or the host's event
 *    loop, and a failure is swallowed (the record still fills at the next `recall` read).
 *
 * 2. After a compaction, give the session its own constraint back without storing a new
 *    operator message or spending an extra turn. Of the three paths a native probe found
 *    (memory-probes-20261207/opencode/NOTES.txt) — rewriting the next prompt, a synthetic
 *    message at `session.compaction.ended`, and a system part added by the `context` hook — only
 *    the third reaches the model exactly once, inside the very next primary request, without
 *    ever being stored (confirmed: the fixture provider saw the marker on that one request only,
 *    and the session's own `session_message` rows never carried it). This plugin tracks which
 *    sessions have a compaction pending and clears the flag the moment it has injected once, so
 *    a session that compacts mid-turn is covered by the rest of that same turn and a session
 *    that compacts between turns is covered by its next one.
 *
 * `session.viewed` is read only to decide the installation path above is not a candidate: a
 * `run` prompt and a typed prompt reach the `prompt` hook identically, so this plugin cannot
 * mark either on its own. The database column `session_v2.time_viewed` already carries that
 * fact for the reader (`shared/memory/opencode.py`); this plugin does not duplicate it.
 */
import { spawn } from "node:child_process"
import { appendFileSync } from "node:fs"
import { homedir } from "node:os"
import { join } from "node:path"

const DEBUG = process.env.MRCALL_MEMORY_DEBUG
function dbg(...args: unknown[]): void {
  if (!DEBUG) return
  try { appendFileSync(DEBUG, JSON.stringify(args) + "\n") } catch {}
}

function recallEntry(): string {
  return join(process.env.MRCALL_KIT_HOME ?? join(homedir(), ".config", "mrcall-ai-kit"), "recall")
}

function run(args: string[]): Promise<{ status: number | null; stdout: string }> {
  return new Promise((resolve) => {
    const child = spawn("python3", [recallEntry(), ...args], { stdio: ["ignore", "pipe", "ignore"] })
    let stdout = ""
    child.stdout?.on("data", (chunk) => { stdout += chunk })
    child.on("error", () => resolve({ status: null, stdout: "" }))
    child.on("close", (status) => resolve({ status, stdout }))
  })
}

function importSession(sessionID: string): void {
  dbg("importSession", sessionID)
  run(["import", "--client", "opencode", "--session", sessionID, "--budget", "1"])
    .then((r) => dbg("importSession-done", sessionID, r))
    .catch((e) => dbg("importSession-error", sessionID, String(e)))
}

export default {
  id: "mrcall-memory",
  async setup(ctx: any) {
    dbg("setup-start")
    const pendingCompaction = new Set<string>()

    ctx.session.hook("context", async (input: any) => {
      const sessionID = input.sessionID
      if (!sessionID || !pendingCompaction.has(sessionID)) return
      pendingCompaction.delete(sessionID)
      const { status, stdout } = await run(["slice", "after-compaction", "--client", "opencode", "--session", sessionID])
      const text = status === 0 ? stdout.trim() : ""
      if (text) input.system.push({ type: "text", text })
    })

    // Not awaited: `setup` must return once the hook and the loop below are registered, or the
    // host would wait on this never-resolving promise before treating the plugin as loaded.
    void (async () => {
      dbg("subscribe-start")
      for await (const event of ctx.event.subscribe()) {
        const sessionID = event?.data?.sessionID
        dbg("event", event.type, sessionID)
        if (!sessionID) continue
        switch (event.type) {
          case "session.execution.succeeded":
          case "session.execution.failed":
          case "session.execution.interrupted":
            importSession(sessionID)
            break
          case "session.compaction.ended":
            pendingCompaction.add(sessionID)
            break
        }
      }
    })()
  },
}
