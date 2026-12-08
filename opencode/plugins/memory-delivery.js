/**
 * Pure, framework-free per-session state machine behind the OpenCode memory plugin's
 * after-compaction delivery (memory.ts, M2 task item 2; design contract, docs/memory.md "After
 * a compaction"). No opencode/effect import here on purpose, the same separation
 * opencode/plugins/auto-av-v2/protocol.js uses: this module is unit-testable with plain `node`,
 * with no client started (tests/test_memory_opencode_delivery.mjs).
 *
 * The requirement: once a session has compacted, the SAME, already-computed text is delivered
 * on every following request of that session -- not only the one right after the compaction --
 * with stable bytes between two compactions so a provider can cache the request, refreshed only
 * when a NEW compaction happens. Nothing here is stored as a session message, and computing the
 * text costs one `recall slice after-compaction` call per compaction, never one per request.
 *
 * Three signals arm a recompute:
 *   - `armFromHook(id)`: the `compaction` hook, fired synchronously for every real compaction --
 *     the authoritative "a NEW compaction just happened" signal. Always arms, unconditionally:
 *     a session already delivering a previous compaction's text still needs a fresh one.
 *   - `armFromEvent(id)`: the `session.compaction.ended` event, which this client's own event
 *     loop can still deliver well after the hook already handled the very same compaction (the
 *     native defect this module closes: the old one-shot design treated this as a second, later
 *     arming of the SAME compaction and delivered it twice). It arms only as a fallback for a
 *     session this process has no record of at all -- never once a hook or a prior recompute has
 *     already established state, so the event can never re-arm what the hook already delivered.
 *   - the store itself, through `needsStoreCheck`/`recordStoreChecked`: after the host's
 *     background service restarts, this module's own in-memory state starts empty again, even
 *     for a session that compacted before the restart. The caller asks the store once per
 *     session (never once per request) whether a compaction already exists there; a positive
 *     answer arms a recompute exactly as the hook would have.
 */

export function createCompactionDelivery() {
  const pendingRecompute = new Set()
  const deliverText = new Map()
  const checkedStore = new Set()

  return {
    armFromHook(sessionID) {
      pendingRecompute.add(sessionID)
    },
    armFromEvent(sessionID) {
      if (!pendingRecompute.has(sessionID) && !deliverText.has(sessionID)) {
        pendingRecompute.add(sessionID)
      }
    },
    needsStoreCheck(sessionID) {
      return !pendingRecompute.has(sessionID) && !deliverText.has(sessionID) && !checkedStore.has(sessionID)
    },
    recordStoreChecked(sessionID, compacted) {
      checkedStore.add(sessionID)
      if (compacted) pendingRecompute.add(sessionID)
    },
    needsRecompute(sessionID) {
      return pendingRecompute.has(sessionID)
    },
    recomputed(sessionID, text) {
      pendingRecompute.delete(sessionID)
      if (text) deliverText.set(sessionID, text)
    },
    textFor(sessionID) {
      return deliverText.get(sessionID)
    },
    dispose(sessionID) {
      pendingRecompute.delete(sessionID)
      deliverText.delete(sessionID)
      checkedStore.delete(sessionID)
    },
  }
}
