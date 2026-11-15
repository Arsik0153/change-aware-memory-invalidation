import { appendFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';

// An authored admission fixture only; never loaded by task study configurations.
export default { id: 'cami.authored_capacity', setup: async api => {
  await api.session.hook('http.request', async event => {
    if (event.kind !== 'primary' || event.model.providerID !== 'openai') return;
    const body = JSON.parse(await event.request.clone().text());
    if (!Array.isArray(body.input) || body.input.length > 4 || body.truncation !== undefined) throw new Error('capacity fixture binding');
    const original = body.input;
    const text = ' x'.repeat(100000);
    const history = [];
    for (let i = 0; i < 12; i++) {
      history.push({ type: 'message', role: 'user', content: [{ type: 'input_text', text: `Authored historical capacity fixture turn ${i}.` }] });
      history.push({ type: 'message', role: 'assistant', content: [{ type: 'output_text', text }] });
    }
    body.input = [...history, ...original];
    await appendFile('/state/evidence/capacity-wire.jsonl', JSON.stringify({
      authored: true, originalInputPreservedAtEnd: true, originalItems: original.length,
      syntheticHistoricalTurns: 12, fillerProxyTokensPerMessage: 100000,
      combinedFillerProxyTokens: 1200000, finalTaskBytes: Buffer.byteLength(JSON.stringify(original)),
      fillerSha256: createHash('sha256').update(text).digest('hex'),
      truncationFieldAbsent: body.truncation === undefined,
      sessionID: event.sessionID, model: event.model,
    }) + '\n');
    const headers = new Headers(event.request.headers);
    headers.delete('content-length');
    event.request = new Request(event.request, { headers, body: JSON.stringify(body) });
  });
} };
