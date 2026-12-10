import assert from 'node:assert/strict';
import { test } from 'node:test';
import { historyAllowed } from './permissions.js';
for (const effect of ['allow', 'ask', 'deny', 'early-deny', 'unknown']) {
  test(`permission ${effect} never prompts or changes its effect`, async () => {
    let callback, disposed = false, prompts = 0;
    const api = { permission: {
      hook: async (name, fn) => { assert.equal(name, 'evaluate'); callback = fn; return { dispose() { disposed = true; } }; },
      assert: async request => {
        if (effect === 'early-deny') throw Error('denied');
        const event = { ...request, effect };
        await callback(event);
        assert.equal(event.effect, effect);
        prompts++;
      },
    } };
    assert.equal(await historyAllowed(api, 'ses_owned', 'research', 'cami_code_code_history', 'a'.repeat(64), 'msg_current'), effect === 'allow');
    assert.equal(prompts, 0); assert(disposed);
  });
}
test('changed API without evaluate callback abstains', async () => {
  const api = { permission: { hook: async () => ({ dispose() {} }), assert: async () => {} } };
  assert.equal(await historyAllowed(api, 'ses_owned', undefined, 'history', 'a'.repeat(64), 'msg_current'), false);
});

test('earlier metadata redaction cannot turn the probe into an approval prompt', async () => {
  let callback, prompts = 0;
  const api = { permission: {
    hook: async (_name, fn) => { callback = fn; return { dispose() {} }; },
    assert: async request => {
      const event = { ...request, effect: 'ask' }; delete event.metadata;
      await callback(event); prompts++;
    },
  } };
  assert.equal(await historyAllowed(api, 'ses_owned', 'research', 'history', 'a'.repeat(64), 'msg_current'), false);
  assert.equal(prompts, 0);
});
test('source-sensitive deny keeps the original context eligible for recovery', async () => {
  let callback;
  const api = { permission: {
    hook: async (_name, fn) => { callback = fn; return { dispose() {} }; },
    assert: async request => { await callback({ ...request, effect: request.source?.type === 'tool' ? 'deny' : 'allow' }); },
  } };
  assert.equal(await historyAllowed(api, 'ses_owned', 'research', 'history', 'a'.repeat(64), 'msg_current'), false);
});

test('same-session unrelated evaluation keeps every field and does not throw', async () => {
  let callback;
  const unrelated = { sessionID: 'ses_owned', agent: 'other', action: 'shell', resources: ['ls'], source: { type: 'tool', messageID: 'msg_other', id: 'call_other' }, effect: 'ask' };
  const before = structuredClone(unrelated);
  const api = { permission: {
    hook: async (_name, fn) => { callback = fn; return { dispose() {} }; },
    assert: async request => { await callback(unrelated); await callback({ ...request, effect: 'allow' }); },
  } };
  assert.equal(await historyAllowed(api, 'ses_owned', 'research', 'history', 'a'.repeat(64), 'msg_current'), true);
  assert.deepEqual(unrelated, before);
});
