// Build-time helper for Dockerfile.dsh: fetch the Super-agent source pinned in orchestration.lock.json and
// extract it. The archive's top directory must be <repo>-<full commit>, which binds the bytes to the pinned commit.
//   node fetch-superagent.mjs <orchestration.lock.json> <destination>
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';

const [lockFile, destination] = process.argv.slice(2);
if (!lockFile || !destination) throw new Error('usage: fetch-superagent.mjs <lock> <destination>');
const {repo, commit} = JSON.parse(fs.readFileSync(lockFile, 'utf8')).superagent;
if (!/^[0-9a-f]{40}$/.test(commit) || !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo)) throw new Error('Invalid Super-agent pin');

const url = `https://codeload.github.com/${repo}/tar.gz/${commit}`;
const response = await fetch(url, {redirect: 'follow', signal: AbortSignal.timeout(300000)});
if (!response.ok) throw new Error(`Download failed: HTTP ${response.status} ${url}`);
const archive = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'superagent-')), 'source.tar.gz');
fs.writeFileSync(archive, Buffer.from(await response.arrayBuffer()));

const tops = new Set(execFileSync('tar', ['-tzf', archive], {encoding: 'utf8', maxBuffer: 64 * 1024 * 1024})
  .split('\n').filter(Boolean).map(name => name.split('/')[0]));
if (tops.size !== 1 || ![...tops][0].endsWith('-' + commit)) throw new Error(`Archive does not contain commit ${commit}: ${[...tops]}`);

fs.mkdirSync(destination, {recursive: true});
execFileSync('tar', ['-xzf', archive, '-C', destination, '--strip-components=1', '--no-same-owner']);
for (const required of ['src/core/index.ts', 'src/app/store.ts']) {
  if (!fs.existsSync(path.join(destination, required))) throw new Error('Unexpected Super-agent layout: missing ' + required);
}
fs.rmSync(path.dirname(archive), {recursive: true, force: true});
console.log(`Super-agent ${repo}@${commit} extracted to ${destination}`);
