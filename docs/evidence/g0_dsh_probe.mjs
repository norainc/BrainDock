// G0 only: invoke the installed DSH public MCP probe, with no profile or model.
import { pathToFileURL } from 'node:url';
import { readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';

const root = path.resolve(import.meta.dirname, '../..');
const installed = 'D:/Program Files/DeepSeek Harness/resources/app.asar/dsh/node_modules/@deepseek-ai';
const { probeServer } = await import(pathToFileURL(installed + '/dsh-mcp-client/lib/index.js').href);
const packageInfo = JSON.parse(await readFile(installed + '/dsh-mcp-client/package.json', 'utf8'));
const python = path.join(root, 'runtime/g0/venv/Scripts/python.exe');
const cases = [
  ['full', { command: python, args: [path.join(root, 'docs/evidence/g0_dummy_mcp.py')] }],
  ['proxy', { command: python, args: [path.join(root, 'docs/evidence/g0_dummy_mcp.py'), '--proxy'] }],
  ['bm', { command: path.join(root, 'runtime/g0/venv/Scripts/bm.exe'), args: ['mcp', '--project', 'main'],
    env: { BASIC_MEMORY_CONFIG_DIR: path.join(root, 'runtime/g0/obsidian-loop/bm-c'),
      BASIC_MEMORY_HOME: path.join(root, 'runtime/g0/obsidian-loop/vault-c'), BASIC_MEMORY_AUTO_UPDATE: 'false',
      FASTMCP_SHOW_SERVER_BANNER: 'false', PYTHONUTF8: '1', HF_HUB_OFFLINE: '1' } }],
  ['missing-command', { command: path.join(root, 'runtime/g0/does-not-exist.exe'), args: [] }],
];
const runs = [];
for (const [name, transport] of cases) {
  const result = await probeServer({}, { serverName: 'kce-g0-' + name, transport: 'stdio',
    env: {}, cwd: path.join(root, 'runtime/g0'), expandTemplates: false, closeTimeoutMs: 3000, ...transport },
    { timeoutMs: 30000 });
  runs.push({ name, result });
  console.log(name, JSON.stringify(result));
}
const record = { verified_at: new Date().toISOString(), package_version: packageInfo.version,
  node_version: process.version, electron_version: process.versions.electron, runs,
  scope: 'Installed DSH public probe only. No profile registration, model inference, knowledge read, native/PTC effectiveness or token savings certification.' };
await writeFile(path.join(root, 'docs/evidence/G0-dsh-probe.json'), JSON.stringify(record, null, 2), 'utf8');
if (runs.some(({name, result}) => !result.closeConfirmed ||
    (name === 'missing-command' ? result.ok : !result.ok))) process.exitCode = 1;
