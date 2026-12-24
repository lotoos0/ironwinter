import {test} from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {existsSync, readFileSync, writeFileSync, unlinkSync} from 'node:fs';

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