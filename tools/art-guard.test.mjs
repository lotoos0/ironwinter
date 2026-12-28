import {createHash} from 'node:crypto';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {existsSync, readFileSync, writeFileSync, unlinkSync} from 'node:fs';
import {artGuardPlugin, scanBundledSourceForImages} from '../apps/web/plugins/artGuard.mjs';

const noAssets = [];

function runGenerateBundle(bundle) {
  const plugin = artGuardPlugin();
  plugin.buildStart();
  plugin.generateBundle({}, bundle);
}

const unregisteredPngB64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z5BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const unregisteredSvg = '%3Csvg xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%3E%3C%2Fsvg%3E';

function buildWeb(extraEnv = {}) {
  execFileSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'pipe', encoding: 'utf8', env: {...process.env, ...extraEnv}});
}

const mainPath = 'apps/web/src/main.tsx';
const probeTs = 'apps/web/src/art/guard-inline-probe.ts';
const probeImport = "import './art/guard-inline-probe';\n";

test('normal web build passes the artwork guard', () => {
  buildWeb();
});

test('art guard rejects a kit hash mismatch', {skip: !existsSync('apps/web/src/art/kit/runtime/frost/ui_frost_corner.webp')}, () => {
  const path = 'apps/web/src/art/kit/runtime/frost/ui_frost_corner.webp';
  const saved = readFileSync(path);
  try {
    const buf = Buffer.from(saved);
    buf[buf.length - 1] ^= 0x01;
    writeFileSync(path, buf);
    assert.throws(() => buildWeb(), /Art guard:/);
  } finally {
    writeFileSync(path, saved);
  }
});

test('art guard rejects internal-review manifest status for a bundled kit file', {skip: !existsSync('apps/web/src/art/kit/runtime/frost/ui_frost_corner.webp')}, () => {
  const manifestPath = 'assets/manifest.json';
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  const asset = manifest.assets.find(a => a.path === 'apps/web/src/art/kit/runtime/frost/ui_frost_corner.webp');
  assert(asset, 'expected kit asset in manifest');
  const saved = structuredClone(manifest);
  const entry = saved.assets.find(a => a.id === asset.id);
  entry.status = 'internal-review';
  delete entry.approved_on;
  writeFileSync(manifestPath, JSON.stringify(saved, null, 2) + '\n');
  try {
    assert.throws(() => buildWeb(), /internal-review/);
  } finally {
    writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
  }
});

test('art guard rejects an approved svg hash mismatch', {skip: !existsSync('apps/web/src/art/icons/navigation/city.svg')}, () => {
  const path = 'apps/web/src/art/icons/navigation/city.svg';
  const saved = readFileSync(path, 'utf8');
  try {
    writeFileSync(path, saved + '<!-- probe -->');
    assert.throws(() => buildWeb(), /Art guard:/);
  } finally {
    writeFileSync(path, saved);
  }
});

test('art guard rejects an emitted city sprite hash mismatch', {skip: !existsSync('apps/web/src/city-trial/sprites/housing--city--256w.webp')}, () => {
  const path = 'apps/web/src/city-trial/sprites/housing--city--256w.webp';
  const saved = readFileSync(path);
  try {
    const buf = Buffer.from(saved);
    buf[Math.floor(buf.length / 2)] ^= 0x02;
    writeFileSync(path, buf);
    assert.throws(() => buildWeb(), /Art guard:/);
  } finally {
    writeFileSync(path, saved);
  }
});

test('generateBundle rejects an unregistered base64 image in chunk code', () => {
  const code = `export const x="data:image/png;base64,${unregisteredPngB64}";`;
  assert.throws(() => runGenerateBundle({probe: {type: 'chunk', fileName: 'probe.js', code}}), /unregistered/);
});

test('generateBundle rejects an unregistered inline svg in chunk code', () => {
  const code = `export const x="data:image/svg+xml,${unregisteredSvg}";`;
  assert.throws(() => runGenerateBundle({probe: {type: 'chunk', fileName: 'probe.js', code}}), /unregistered/);
});

test('generateBundle accepts an approved image hash in chunk code', () => {
  const manifestPath = 'assets/manifest.json';
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  const probeBytes = Buffer.from('ironwinter-art-guard-chunk-approved');
  const sha256 = createHash('sha256').update(probeBytes).digest('hex');
  const saved = structuredClone(manifest);
  saved.assets.push({id: 'test-chunk-approved', path: 'synthetic/chunk-approved.bin', sha256, status: 'approved', approved_on: '2026-12-25'});
  writeFileSync(manifestPath, JSON.stringify(saved, null, 2) + '\n');
  const b64 = probeBytes.toString('base64');
  const code = `export const x="data:image/png;base64,${b64}";`;
  try {
    runGenerateBundle({probe: {type: 'chunk', fileName: 'probe.js', code}});
  } finally {
    writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
  }
});

test('generateBundle rejects an internal-review image hash in chunk code', () => {
  const manifestPath = 'assets/manifest.json';
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  const probeBytes = Buffer.from('ironwinter-art-guard-chunk-probe');
  const sha256 = createHash('sha256').update(probeBytes).digest('hex');
  const saved = structuredClone(manifest);
  saved.assets.push({id: 'test-chunk-probe', path: 'synthetic/chunk-probe.bin', sha256, status: 'internal-review'});
  writeFileSync(manifestPath, JSON.stringify(saved, null, 2) + '\n');
  const b64 = probeBytes.toString('base64');
  const code = `export const x="data:image/png;base64,${b64}";`;
  try {
    assert.throws(() => runGenerateBundle({probe: {type: 'chunk', fileName: 'probe.js', code}}), /internal-review/);
  } finally {
    writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
  }
});

test('generateBundle accepts a chunk without images', () => {
  runGenerateBundle({probe: {type: 'chunk', fileName: 'probe.js', code: 'console.log("ok");'}});
});

test('scan rejects lowercase percent-encoded svg in chunk text', () => {
  const svg = '%3csvg%20xmlns%3D%22http://www.w3.org/2000/svg%22%3E%3C/svg%3E';
  const code = `data:image/svg+xml,${svg}`;
  assert.throws(() => scanBundledSourceForImages(code, 'chunk', noAssets), /unregistered/);
});

test('scan rejects lowercase percent-encoded svg in css url()', () => {
  const svg = '%3csvg%20xmlns%3D%22http://www.w3.org/2000/svg%22%3E%3C/svg%3E';
  const css = `.icon{background:url(data:image/svg+xml,${svg})}`;
  assert.throws(() => runGenerateBundle({
    sheet: {type: 'asset', fileName: 'probe.css', source: css},
  }), /unregistered/);
});

test('scan rejects svg utf8 and charset parameter forms', () => {
  assert.throws(() => scanBundledSourceForImages(
    'data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg"></svg>', 'chunk', noAssets), /unregistered/);
  assert.throws(() => scanBundledSourceForImages(
    'data:image/svg+xml;charset=US-ASCII,%3Csvg%20xmlns%3D%22http://www.w3.org/2000/svg%22%3E%3C/svg%3E',
    'chunk', noAssets), /unregistered/);
});

test('scan rejects svg with charset and base64 parameters', () => {
  const b64 = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"></svg>').toString('base64');
  assert.throws(() => scanBundledSourceForImages(
    `data:image/svg+xml;charset=utf-8;base64,${b64}`, 'chunk', noAssets), /unregistered/);
});

test('scan skips runtime svg template placeholder after comma', () => {
  scanBundledSourceForImages(
    'data:image/svg+xml;charset=utf-8,${encodeURIComponent(await response.text())}', 'chunk', noAssets);
});

test('scan throws on malformed svg percent encoding', () => {
  assert.throws(() => scanBundledSourceForImages('data:image/svg+xml,%ZZ', 'chunk', noAssets), /malformed percent-encoding/);
});

test('generateBundle rejects quoted raster and svg data uris in css', () => {
  const svg = '%3csvg%20xmlns%3D%22http://www.w3.org/2000/svg%22%3E%3C/svg%3E';
  const css = `.a{background:url("data:image/png;base64,QUJD")}.b{background:url('data:image/webp;base64,QUJD')}.c{background:url("${`data:image/svg+xml,${svg}`}")}`;
  assert.throws(() => runGenerateBundle({
    sheet: {type: 'asset', fileName: 'probe.css', source: css},
  }), /unregistered/);
});

test('generateBundle accepts approved raster data uri in quoted css', () => {
  const manifestPath = 'assets/manifest.json';
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  const probeBytes = Buffer.from('ironwinter-art-guard-css-approved');
  const sha256 = createHash('sha256').update(probeBytes).digest('hex');
  const saved = structuredClone(manifest);
  saved.assets.push({id: 'test-css-approved', path: 'synthetic/css-approved.bin', sha256, status: 'approved', approved_on: '2026-12-25'});
  writeFileSync(manifestPath, JSON.stringify(saved, null, 2) + '\n');
  const b64 = probeBytes.toString('base64');
  const css = `.ok{background:url("data:image/png;base64,${b64}")}`;
  try {
    runGenerateBundle({sheet: {type: 'asset', fileName: 'probe.css', source: css}});
  } finally {
    writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
  }
});

test('scan rejects extra-parameter and uppercase raster data uris in chunk text', () => {
  assert.throws(() => scanBundledSourceForImages('data:image/png;name=x;base64,QUJD', 'chunk', noAssets), /unregistered/);
  assert.throws(() => scanBundledSourceForImages('DATA:IMAGE/PNG;BASE64,QUJD', 'chunk', noAssets), /unregistered/);
});

test('art guard rejects an inlined svg with internal-review status', {skip: !existsSync('apps/web/src/art/icons/navigation/city.svg')}, () => {
  const manifestPath = 'assets/manifest.json';
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  const asset = manifest.assets.find(a => a.path === 'apps/web/src/art/icons/navigation/city.svg');
  assert(asset, 'expected city.svg in manifest');
  const savedManifest = structuredClone(manifest);
  const entry = savedManifest.assets.find(a => a.id === asset.id);
  entry.status = 'internal-review';
  delete entry.approved_on;
  const mainSaved = readFileSync(mainPath, 'utf8');
  writeFileSync(probeTs, "import icon from './icons/navigation/city.svg?inline';\nvoid icon;\n");
  writeFileSync(mainPath, probeImport + mainSaved);
  writeFileSync(manifestPath, JSON.stringify(savedManifest, null, 2) + '\n');
  try {
    assert.throws(() => buildWeb(), /internal-review/);
  } finally {
    writeFileSync(manifestPath, JSON.stringify(manifest, null, 2) + '\n');
    writeFileSync(mainPath, mainSaved);
    if (existsSync(probeTs)) unlinkSync(probeTs);
  }
});