import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const runtime = process.env.DRAWIO_RUNTIME || 'D:/CodexRuntime/drawio-tools';
const {Graphviz} = await import(pathToFileURL(path.join(runtime, 'node_modules/@hpcc-js/wasm/dist/index.js')));
const args = process.argv.slice(2);
if (args.includes('-V') || args.includes('--version')) {
  process.stdout.write('dot - Graphviz WASM (@hpcc-js/wasm 2.36.0)\n');
  process.exit(0);
}
let format = 'plain';
let output;
let input;
for (let i = 0; i < args.length; i++) {
  const arg = args[i];
  if (arg === '-T') format = args[++i];
  else if (arg.startsWith('-T')) format = arg.slice(2);
  else if (arg === '-o') output = args[++i];
  else if (arg === '-K') i++;
  else if (arg.startsWith('-K')) {
    if (arg !== '-Kdot') throw new Error('This runtime supports the dot engine only');
  } else if (arg.startsWith('-')) throw new Error(`Unsupported Graphviz argument: ${arg}`);
  else if (input) throw new Error('Use one DOT input file per invocation');
  else input = arg;
}
let source;
if (input) source = await fs.readFile(input, 'utf8');
else {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  source = Buffer.concat(chunks).toString('utf8');
}
const graphviz = await Graphviz.load();
const result = graphviz.layout(source, format, 'dot');
if (output) await fs.writeFile(output, result, 'utf8');
else process.stdout.write(result);
