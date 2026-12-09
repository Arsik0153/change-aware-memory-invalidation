import {readFile, appendFile} from 'node:fs/promises';

const keys = ['HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
  'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'];

export default {id: 'cami.task_proxy_environment', setup: async (api) => {
  const overlay = JSON.parse(await readFile(process.env.CAMI_TASK_PROXY_ENV_FILE, 'utf8'));
  if (!overlay || Array.isArray(overlay) || typeof overlay !== 'object' ||
      Object.entries(overlay).some(([key, value]) => !keys.includes(key) || typeof value !== 'string')) {
    throw new Error('Invalid explicit task proxy environment');
  }
  const provider = Object.fromEntries(keys.map(key => [key, process.env[key]]));
  await api.shell.hook('create.before', async (event) => {
    for (const key of keys) {
      if (Object.hasOwn(overlay, key)) event.env[key] = overlay[key];
      else delete event.env[key];
    }
    // Neither command text nor proxy values (which may contain credentials)
    // belong in evidence. Command-level assignments execute after this hook.
    await appendFile(process.env.CAMI_TASK_PROXY_AUDIT_FILE, JSON.stringify({
      boundary: 'shell.create.before',
      restored_keys: keys.filter(key => Object.hasOwn(overlay, key)),
      removed_keys: keys.filter(key => !Object.hasOwn(overlay, key)),
      provider_environment_unchanged: keys.every(key => process.env[key] === provider[key]),
    }) + '\n');
  });
}};
