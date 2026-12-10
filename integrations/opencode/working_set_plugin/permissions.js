// Probe the same permission action as pinned OpenCode's MCP adapter, without asking.
// A temporary last evaluate hook aborts evaluation before Permission.assert can prompt.
import { randomUUID } from 'node:crypto';
export async function historyAllowed(api, sessionID, agent, action, reference, messageID) {
  const nonce = randomUUID();
  let observed = false, allowed = false, disposed = false;
  const guard = await api.permission.hook('evaluate', event => {
    // Called only after stock/own-loader admission. Builtin effect hooks preserve
    // source identity. Metadata may be redacted; unrelated evaluations are untouched.
    if (event?.source?.id !== nonce) return;
    observed = event.sessionID === sessionID && event.agent === agent && event.action === action
      && Array.isArray(event.resources) && event.resources.length === 1 && event.resources[0] === '*'
      && event.source?.type === 'tool' && event.source.messageID === messageID && event.source.id === nonce;
    allowed = observed && event.effect === 'allow';
    throw new Error('cami retention non-prompt permission observation');
  });
  try {
    await api.permission.assert({ sessionID, agent, action, resources: ['*'],
      source: { type: 'tool', messageID, id: nonce }, metadata: { input: { ref: reference } } });
    // Evaluation must have been aborted by our hook. Any changed API abstains.
    allowed = false;
  } catch {
    // Early deny never reaches evaluate; ask is observed but never reaches a prompt.
  } finally {
    try { await guard.dispose(); disposed = true; } catch { allowed = false; }
  }
  return observed && allowed && disposed;
}
