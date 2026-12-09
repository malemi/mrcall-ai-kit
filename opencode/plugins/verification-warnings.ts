/**
 * mrcall-ai-kit verification-warnings plugin for OpenCode 2 (default definition: `{id, setup}`,
 * the shape 2.0.32 requires to load a plugin at all — the earlier `({client, directory}) =>
 * ({...})` export this file used to carry never loads there,
 * docs/known-issues-and-solutions.md#opencode-2-refuses-a-plugin-that-has-no-default-definition).
 *
 * Detection reuses the same pre-mutation point opencode/plugins/scope-guard.ts ported first:
 * `ctx.tool.hook("execute.before", handler)`, confirmed by native probe (2026-12-09, opencode
 * 2.0.32) to run before every tool call, file-mutating or not.
 *
 * Delivery is a real, stated limit, not a silent one. The OpenCode 1 version of this file called
 * `client.tui.showToast(...)` to surface a warning in the terminal UI. That call has no
 * equivalent here: `tui` is absent from the context object the engine builds for a `setup`
 * plugin (confirmed against the object literal the engine constructs for it), and neither
 * `showToast` nor `toast` appears anywhere in the installed 2.0.32 binary. No channel this
 * plugin can reach puts text in front of the operator inside the client — writing to the
 * process's own stdout/stderr only reaches the background service's own log file, never the
 * interactive session. So after this port the plugin loads and evaluates the same advisory on
 * every tool call, but on 2.0.32 it still delivers no visible notification; the difference from
 * before is why (no client-side channel, not a refused plugin) and that `status` can now say the
 * plugin loaded (see the backend's own distinction below) rather than describing a plugin the
 * client never ran at all.
 *
 * OpenCode 1 compatibility: unverified, not kept, for the same reason recorded in
 * opencode/plugins/scope-guard.ts: a native probe against the installed OpenCode 1.17.18 binary
 * did not reach plugin loading before `opencode run` hung, for a cause unrelated to this file.
 */
import { spawnSync } from "node:child_process"
import { join } from "node:path"
import { homedir } from "node:os"

async function sessionDirectory(ctx: any, sessionID: string): Promise<string | null> {
  try {
    const info = await ctx.session.get({ sessionID })
    const directory = info?.location?.directory
    return typeof directory === "string" && directory ? directory : null
  } catch {
    return null
  }
}

export default {
  id: "mrcall-verification-warnings",
  async setup(ctx: any) {
    ctx.tool.hook("execute.before", async (input: any) => {
      try {
        const sessionID = input.sessionID
        if (!sessionID) return
        // Resolved per call, never from ctx.location captured once at setup: the same
        // precaution opencode/plugins/scope-guard.ts and memory.ts take (native defect D2 — one
        // background service process can serve sessions from more than one project).
        const directory = (await sessionDirectory(ctx, sessionID)) ?? ctx.location?.directory
        if (!directory) return
        const backend = join(homedir(), ".config/mrcall-ai-kit/verification-warnings/verification_warnings.py")
        const bridge =
          "import importlib.util,sys; s=importlib.util.spec_from_file_location('warnings_backend',sys.argv[1]); " +
          "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); " +
          "w=m.evaluate('opencode',sys.argv[2],sys.argv[3]); print(w or '')"
        const result = spawnSync("python3", ["-c", bridge, backend, sessionID, directory], { encoding: "utf8", timeout: 10000 })
        if (result.status !== 0 || !result.stdout.trim()) return
        // No client-side notification channel is reachable from this API on OpenCode 2 (module
        // docstring). The warning is evaluated so the backend's own state stays current, but
        // nothing short of a client capable of showing it is delivered here.
      } catch {}
    })
  },
}
