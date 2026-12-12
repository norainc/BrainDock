// Installed DSH public tool bridge + its installed SDK. No profile, model or credentials.
import { pathToFileURL } from 'node:url';
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '../..');
const output = path.join(root, 'docs/evidence', process.argv[2] ?? 'KCE-012-dsh.json');
const installed = 'D:/Program Files/DeepSeek Harness/resources/app.asar/dsh/node_modules/';
const publicPackage = '@deepseek-ai/dsh-mcp-client/';
const index = JSON.parse(await readFile(path.join(root, 'docs/evidence/G0-dsh-runtime-source-index.json'), 'utf8'));
const verifiedFiles = [];
for (const name of [publicPackage + 'lib/index.js', publicPackage + 'package.json']) {
  const raw = await readFile(installed + name);
  const sha256 = createHash('sha256').update(raw).digest('hex');
  if (index.find(item => item.path === 'dsh/node_modules/' + name)?.sha256 !== sha256) throw new Error('Installed DSH differs from reviewed source');
  verifiedFiles.push({ name, sha256 });
}
const { createMcpToolDefinition, probeServer } = await import(pathToFileURL(installed + publicPackage + 'lib/index.js').href);
const { Client } = await import(pathToFileURL(installed + '@modelcontextprotocol/client/dist/index.mjs').href);
const { StdioClientTransport } = await import(pathToFileURL(installed + '@modelcontextprotocol/client/dist/stdio.mjs').href);
const reviewed = JSON.parse(await readFile(path.join(root, 'docs/evidence/KCE-012-reviewed-fixture.json'), 'utf8'));
const live = JSON.parse(await readFile(path.join(root, 'docs/evidence/KCE-012-live.json'), 'utf8'));
const base = live.fixture;
const stamp = path.basename(output, '.json');
const draftId = 'KB-DSH-' + stamp.replaceAll(/[^A-Za-z0-9-]/g, '-');
await writeFile(path.join(base, stamp + '.yaml'), await readFile(path.join(base, 'deployment.yaml')), { flag: 'wx' });
await writeFile(path.join(base, stamp + '.harness.json'), JSON.stringify({ version: 1, domain_id: 'synthetic-harness', harness: 'deepseek',
  harness_version: '0.2.2-rc.3', model_provider: null, allowed_tools: ['kb_search', 'kb_read', 'kb_capture'], access_epoch: 1, capture_scope: 'personal' }), { flag: 'wx' });
const spec = { command: live.transport.command, args: ['-I', path.join(root, 'scripts/kce-mcp.py'), '--config', path.join(base, stamp + '.yaml')],
  env: { PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1' }, cwd: path.join(base, 'consumer') };
const probe = await probeServer({}, { serverName: 'kce012', transport: 'stdio', ...spec, expandTemplates: false, closeTimeoutMs: 3000 }, { timeoutMs: 30000 });
const client = new Client({ name: 'kce012-installed-dsh-bridge', version: '0.1.0' }, { capabilities: {}, versionNegotiation: { mode: 'auto' } });
const transport = new StdioClientTransport(spec);
const records = [], checks = [{ name: 'installed-public-probe', passed: probe.ok && probe.closeConfirmed && probe.toolNames.length === 3 }];
let closed = false;
client.onclose = () => { closed = true; };
try {
  await client.connect(transport);
  const tools = (await client.listTools()).tools;
  for (const [name, args, expected] of [
    ['kb_read', { id: reviewed.approved.id, revision: 999 }, 'CONFLICT'],
    ['kb_read', { id: live.approved.id }, 'FORBIDDEN'],
    ['kb_read', { id: reviewed.approved.id, revision: 1 }, null],
    ['kb_search', { query: 'KCE012_MODEL_DRAFT' }, null],
    ['kb_capture', { content: `---\nid: ${draftId}\ntitle: Synthetic DSH bridge\ntype: concept\ndomain: engineering\ntopics: []\nscope: personal\nsensitivity: private\nstatus: draft\nconfidence: unverified\nrevision: 1\ncreated_at: '2026-12-01'\nupdated_at: '2026-12-01'\nsummary: Synthetic only\nsources: [SRC-SYNTHETIC]\nrelated: []\nproject_refs: []\nembed: false\n---\n\nKCE012_DSH_DRAFT. Synthetic only.` }, null],
    ['kb_read', { id: draftId }, 'FORBIDDEN'],
  ]) {
    const tool = tools.find(tool => tool.name === name);
    if (!tool) throw new Error('Expected tool missing');
    const definition = createMcpToolDefinition({}, { name: 'mcp__kce012__' + name, rawName: name, inputSchema: tool.inputSchema,
      description: tool.description, taskRequired: false, call: (args, exec) => client.callTool({ name, arguments: args }, { signal: exec.signal, timeout: 120000 }) });
    try {
      const result = await definition.execute(args, { signal: AbortSignal.timeout(120000) });
      const data = result.structuredContent ?? JSON.parse(result.content.filter(item => item.type === 'text').map(item => item.text).join(''));
      records.push({ tool: name, result: data });
      checks.push({ name: name + '-' + records.length, passed: expected === null && data.ok === true && data.untrusted_data === true });
      if (name === 'kb_read') checks.push({ name: 'codex-draft-cross-read', passed: data.data.content.includes('KCE012_MODEL_DRAFT') && data.data.id === reviewed.approved.id
        && data.data.revision === reviewed.approved.revision && data.data.sources[0] === 'SRC-SYNTHETIC' });
    } catch (error) {
      records.push({ tool: name, error: String(error) });
      checks.push({ name: name + '-' + records.length, passed: expected !== null && String(error).includes(expected) });
    }
  }
} finally {
  await client.close();
}
checks.push({ name: 'sdk-close-observed', passed: closed });
const record = { package_version: '0.2.2-rc.3', sdk_version: '2.2.0', node_version: process.version, electron_version: process.versions.electron,
  verified_at: new Date().toISOString(), verifiedFiles, fixture: base, probe, records, checks, failed: checks.filter(check => !check.passed).length,
  model_status: 'Not tested: no isolated approved DeepSeek model route configured; no credentials or live profile read',
  scope: 'Installed public createMcpToolDefinition + installed MCP SDK actual read/write, no live profile registry, native/PTC executor, model inference or A12 certification' };
await writeFile(output, JSON.stringify(record, null, 2), { flag: 'wx' });
console.log(JSON.stringify({ checks: checks.length, failed: record.failed }));
if (record.failed) process.exitCode = 1;
