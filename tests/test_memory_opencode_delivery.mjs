import assert from 'node:assert/strict';
import { createCompactionDelivery } from '../opencode/plugins/memory-delivery.js';

// A hook-armed session recomputes once, then keeps delivering the same cached text on every
// following request until a new compaction arms it again (M2 task item 2: "the text given back
// after a compaction stays in force for the session, not only for the request that follows it").
{
  const d = createCompactionDelivery();
  assert.equal(d.needsStoreCheck('s1'), true);
  d.armFromHook('s1');
  assert.equal(d.needsStoreCheck('s1'), false, 'a session already armed never needs the store check');
  assert.equal(d.needsRecompute('s1'), true);
  d.recomputed('s1', 'CONSTRAINT-A');
  assert.equal(d.needsRecompute('s1'), false);
  assert.equal(d.textFor('s1'), 'CONSTRAINT-A');
  // Three more requests of the same session, no new compaction: the exact same cached text,
  // never recomputed, never re-checked against the store.
  for (let i = 0; i < 3; i++) {
    assert.equal(d.needsStoreCheck('s1'), false);
    assert.equal(d.needsRecompute('s1'), false);
    assert.equal(d.textFor('s1'), 'CONSTRAINT-A');
  }
}
console.log('Cached text stays in force on every request until the next compaction: passed.');

// A second, real compaction (the hook fires again) refreshes the cached text -- stable bytes
// between the two compactions, a fresh value after the second one.
{
  const d = createCompactionDelivery();
  d.armFromHook('s1');
  d.recomputed('s1', 'CONSTRAINT-A');
  assert.equal(d.textFor('s1'), 'CONSTRAINT-A');
  d.armFromHook('s1');
  assert.equal(d.needsRecompute('s1'), true, 'the hook always arms a fresh recompute, even mid-delivery');
  assert.equal(d.textFor('s1'), 'CONSTRAINT-A', 'the stale text is still served until the recompute actually happens');
  d.recomputed('s1', 'CONSTRAINT-B');
  assert.equal(d.textFor('s1'), 'CONSTRAINT-B');
  assert.equal(d.needsRecompute('s1'), false);
}
console.log('A new compaction refreshes the cached text: passed.');

// The late `session.compaction.ended` event, arriving after the hook already delivered for the
// SAME compaction, must never re-arm it (the native round-5 defect: hook + event both armed the
// one-shot design, 4 delivery rows for 2 real compactions).
{
  const d = createCompactionDelivery();
  d.armFromHook('s1');
  d.recomputed('s1', 'CONSTRAINT-A');
  d.armFromEvent('s1'); // the late event for the compaction already delivered above
  assert.equal(d.needsRecompute('s1'), false, 'the late event must not re-arm an already-delivered compaction');
  assert.equal(d.textFor('s1'), 'CONSTRAINT-A');
}
console.log('A late compaction.ended event never re-arms an already-delivered compaction: passed.');

// The event IS the only signal for a session this process has never seen armed at all (the
// stated fallback for whichever ordering a future version gives these two signals).
{
  const d = createCompactionDelivery();
  assert.equal(d.needsRecompute('s1'), false);
  d.armFromEvent('s1');
  assert.equal(d.needsRecompute('s1'), true, 'the event arms a session with no prior record at all');
  d.recomputed('s1', 'CONSTRAINT-A');
  assert.equal(d.textFor('s1'), 'CONSTRAINT-A');
}
console.log('The event is a working fallback for an unseen session: passed.');

// Restart recovery: a session this process has never seen (no hook, no event yet) needs exactly
// one store check; a positive answer arms a recompute, a negative answer is remembered so later
// requests of the same, never-compacted session never re-ask the store.
{
  const d = createCompactionDelivery();
  assert.equal(d.needsStoreCheck('compacted-before-restart'), true);
  d.recordStoreChecked('compacted-before-restart', true);
  assert.equal(d.needsStoreCheck('compacted-before-restart'), false, 'checked at most once per session');
  assert.equal(d.needsRecompute('compacted-before-restart'), true);
  d.recomputed('compacted-before-restart', 'CONSTRAINT-RESTORED');
  assert.equal(d.textFor('compacted-before-restart'), 'CONSTRAINT-RESTORED');

  assert.equal(d.needsStoreCheck('never-compacted'), true);
  d.recordStoreChecked('never-compacted', false);
  assert.equal(d.needsStoreCheck('never-compacted'), false);
  assert.equal(d.needsRecompute('never-compacted'), false);
  assert.equal(d.textFor('never-compacted'), undefined);
  // A later, real compaction of this same session still arms normally.
  d.armFromHook('never-compacted');
  assert.equal(d.needsRecompute('never-compacted'), true);
}
console.log('Restart recovery asks the store at most once per session, in both directions: passed.');

// An empty recompute (nothing to deliver) never becomes a cached "" that keeps injecting an
// empty system part forever.
{
  const d = createCompactionDelivery();
  d.armFromHook('s1');
  d.recomputed('s1', '');
  assert.equal(d.textFor('s1'), undefined);
  assert.equal(d.needsRecompute('s1'), false);
}
console.log('An empty recompute caches nothing: passed.');

// `dispose` clears every piece of per-session state at once.
{
  const d = createCompactionDelivery();
  d.armFromHook('s1');
  d.recomputed('s1', 'CONSTRAINT-A');
  d.dispose('s1');
  assert.equal(d.textFor('s1'), undefined);
  assert.equal(d.needsRecompute('s1'), false);
  assert.equal(d.needsStoreCheck('s1'), true);
}
console.log('dispose clears all per-session state: passed.');
