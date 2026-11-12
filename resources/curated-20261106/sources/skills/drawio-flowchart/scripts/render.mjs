import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import crypto from 'node:crypto';

const options = {};
for (let i = 2; i < process.argv.length; i += 2) {
  const key = process.argv[i];
  if (!key.startsWith('--') || !process.argv[i + 1]) throw new Error('Use --key value arguments');
  options[key.slice(2)] = process.argv[i + 1];
}
for (const key of ['spec', 'input', 'out-dir', 'name', 'runtime']) {
  if (!options[key]) throw new Error(`Missing --${key}`);
}
const runtime = options.runtime;
const {chromium} = await import(pathToFileURL(path.join(runtime, 'node_modules/playwright-core/index.mjs')));
const harPath = path.join(runtime, 'renderer.har');
const info = JSON.parse(await fs.readFile(path.join(runtime, 'renderer-info.json'), 'utf8'));
const harBytes = await fs.readFile(harPath);
if (crypto.createHash('sha256').update(harBytes).digest('hex') !== info.harSha256) {
  throw new Error('The official renderer snapshot failed its SHA-256 check');
}
const spec = JSON.parse(await fs.readFile(options.spec, 'utf8'));
const xml = await fs.readFile(options.input, 'utf8');
const browser = await chromium.launch({
  executablePath: process.env.DRAWIO_CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: true
});
const context = await browser.newContext({
  viewport: {width: 1700, height: 1100}, deviceScaleFactor: 1,
  serviceWorkers: 'block', offline: true
});
await context.routeFromHAR(harPath, {notFound: 'abort', update: false});
try {
  const page = await context.newPage();
  await page.goto('https://app.diagrams.net/?offline=1', {waitUntil: 'domcontentloaded', timeout: 30000});
  await page.waitForFunction(() => typeof Graph === 'function' && typeof LibavoidRouting === 'object' && window.__libavoidReady, null, {timeout: 30000});
  const actual = await page.evaluate(async ({xml, spec}) => {
    const avoid = await window.__libavoidReady;
    if (!avoid) throw new Error('Official libavoid runtime is unavailable');
    const div = document.createElement('div');
    div.id = 'local-flowchart-renderer';
    div.style.cssText = 'position:fixed;inset:0;z-index:99999;background:white;overflow:visible;';
    document.body.append(div);
    const graph = new Graph(div);
    graph.setEnabled(false);
    graph.setHtmlLabels(false);
    const doc = mxUtils.parseXml(xml);
    if (doc.getElementsByTagName('parsererror').length) throw new Error('Invalid draw.io XML');
    new mxCodec(doc).decode(doc.getElementsByTagName('mxGraphModel')[0], graph.getModel());
    graph.view.setScale(1);
    graph.view.setTranslate(0, 0);
    graph.refresh();
    await document.fonts.ready;
    const model = graph.getModel();
    const before = Object.fromEntries(spec.nodes.map(node => [node.id, {...model.getCell(node.id).geometry}]));
    const edges = Object.values(model.cells).filter(cell => model.isEdge(cell));
    model.beginUpdate();
    try {
      LibavoidRouting.routeCells(graph, avoid, edges, {shapeBufferDistance: 20, idealNudgingDistance: 14}, true);
    } finally {
      model.endUpdate();
    }
    graph.refresh();
    const leafCells = spec.nodes.map(node => model.getCell(node.id));
    const labelEdges = edges.filter(cell => graph.convertValueToString(cell));
    const overlaps = (a, b, padding = 2) => a && b &&
      a.x < b.x + b.width + padding && b.x < a.x + a.width + padding &&
      a.y < b.y + b.height + padding && b.y < a.y + a.height + padding;
    const placements = [];
    graph.setCellStyles('labelBackgroundColor', '#ffffff', labelEdges);
    graph.setCellStyles('labelBorderColor', 'none', labelEdges);
    for (let round = 0; round < 3; round++) {
      let moves = 0;
      for (const cell of labelEdges) {
        const base = cell.geometry.clone();
        const score = geometry => {
          model.setGeometry(cell, geometry);
          graph.view.validate();
          const box = graph.view.getState(cell)?.text?.boundingBox;
          if (!box) return {cost: 1e9, shapeHits: 1, labelHits: 1};
          const shapeHits = leafCells.reduce((n, other) => n + Number(overlaps(box, graph.view.getState(other), 4)), 0);
          const labelHits = labelEdges.reduce((n, other) => n + Number(other !== cell && overlaps(box, graph.view.getState(other)?.text?.boundingBox, 3)), 0);
          return {cost: shapeHits * 10000 + labelHits * 1000 + Math.abs(geometry.y || 0) * .05 + Math.abs(geometry.x || 0), shapeHits, labelHits};
        };
        let best = base;
        let bestScore = score(base);
        if (bestScore.shapeHits || bestScore.labelHits) {
          for (const x of [0, -.35, .35, -.65, .65, -.85, .85]) {
            for (const y of [-14, 14, -28, 28, -44, 44, -62, 62, -84, 84]) {
              const candidate = base.clone();
              candidate.relative = true;
              candidate.x = x;
              candidate.y = y;
              candidate.offset = null;
              const candidateScore = score(candidate);
              if (candidateScore.cost < bestScore.cost) {
                best = candidate;
                bestScore = candidateScore;
              }
            }
          }
        }
        model.setGeometry(cell, best);
        graph.view.validate();
        if (best.x !== base.x || best.y !== base.y) moves++;
        placements.push({round, edge: cell.id, x: best.x, y: best.y, shapeHits: bestScore.shapeHits, labelHits: bestScore.labelHits});
      }
      if (moves === 0) break;
    }
    graph.refresh();
    const rect = state => state ? {x: state.x, y: state.y, width: state.width, height: state.height} : null;
    const nodes = spec.nodes.map(node => {
      const cell = model.getCell(node.id);
      const state = graph.view.getState(cell);
      return {id: node.id, label: graph.convertValueToString(cell), lane: node.lane,
        parent: cell?.parent?.id, kind: node.type,
        geometry: cell?.geometry && {...cell.geometry}, rect: rect(state),
        text: rect(state?.text?.boundingBox), visible: graph.isCellVisible(cell)};
    });
    const containers = spec.lanes.map((lane, index) => {
      const cell = model.getCell(`__lane_${index}`);
      return {id: cell.id, sourceId: lane.id, label: graph.convertValueToString(cell), rect: rect(graph.view.getState(cell))};
    });
    const edgeStates = edges.map(cell => {
      const state = graph.view.getState(cell);
      return {id: cell.id, source: cell.source?.id, target: cell.target?.id,
        label: graph.convertValueToString(cell), parent: cell.parent?.id,
        points: state?.absolutePoints?.filter(Boolean).map(point => ({x: point.x, y: point.y})) || [],
        text: rect(state?.text?.boundingBox), visible: graph.isCellVisible(cell)};
    });
    const changedNodeIds = nodes.filter(node => JSON.stringify(before[node.id]) !== JSON.stringify({...model.getCell(node.id).geometry})).map(node => node.id);
    if (changedNodeIds.length) throw new Error('Routing or label placement moved activity nodes');
    return {nodes, containers, edges: edgeStates, changedNodeIds, placements,
      bounds: rect(graph.getGraphBounds()), modelXml: mxUtils.getXml(new mxCodec().encode(model)),
      svg: mxUtils.getXml(graph.getSvg('#ffffff', 1, 24))};
  }, {xml, spec});
  const name = options.name;
  const out = options['out-dir'];
  const svg = actual.svg;
  const escapedName = name.replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;');
  const nativeXml = `<?xml version="1.0" encoding="UTF-8"?><mxfile host="app.diagrams.net" agent="Codex drawio-flowchart"><diagram id="flow" name="${escapedName}">${actual.modelXml}</diagram></mxfile>`;
  delete actual.svg;
  delete actual.modelXml;
  await fs.writeFile(path.join(out, name + '.drawio'), nativeXml, 'utf8');
  await fs.writeFile(path.join(out, name + '.svg'), svg, 'utf8');
  const width = Number((svg.match(/\bwidth="([0-9.]+)(?:px)?"/) || [])[1]) || Math.ceil(actual.bounds.width + 48);
  const height = Number((svg.match(/\bheight="([0-9.]+)(?:px)?"/) || [])[1]) || Math.ceil(actual.bounds.height + 48);
  const pngScale = Math.min(1, 12000 / Math.max(width, height));
  const preview = await context.newPage();
  await preview.setViewportSize({width: Math.max(200, Math.ceil(width * pngScale)), height: Math.max(160, Math.ceil(height * pngScale))});
  await preview.setContent(`<!doctype html><meta charset="utf-8"><style>html,body{margin:0;background:white}svg{display:block;width:${width * pngScale}px;height:${height * pngScale}px}</style>${svg}`);
  await preview.evaluate(() => document.fonts.ready);
  await preview.screenshot({path: path.join(out, name + '.png'), fullPage: true});
  await preview.close();
  const result = {...actual, rendererVersion: info.version, rendererHarSha256: info.harSha256,
    svgWidth: width, svgHeight: height, pngScale, liveNetworkRequests: [], offline: true};
  await fs.writeFile(path.join(out, name + '.render.json'), JSON.stringify(result, null, 2) + '\n', 'utf8');
  console.log(JSON.stringify({nodes: actual.nodes.length, edges: actual.edges.length, width, height, offline: true}));
} finally {
  await browser.close();
}
