import {test} from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {existsSync, readFileSync, writeFileSync} from 'node:fs';

function buildWeb() {
  execFileSync('pnpm', ['--dir', 'apps/web', 'build'], {stdio: 'pipe', encoding: 'utf8'});
}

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