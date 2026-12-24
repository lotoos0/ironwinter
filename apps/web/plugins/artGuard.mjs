import {createHash} from 'node:crypto';
import {existsSync, readFileSync} from 'node:fs';
import {relative, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const repoRoot = resolve(fileURLToPath(new URL('.', import.meta.url)), '../../..');

function digest(data) {
  return createHash('sha256').update(data).digest('hex');
}

function relPath(abs) {
  return relative(repoRoot, abs).replaceAll('\\', '/');
}

function isProjectOwned(asset) {
  return !asset.status && !asset.sha256;
}

function assertBundledHash(hash, label, assets) {
  const matches = assets.filter(a => a.sha256 === hash);
  if (!matches.length) {
    throw new Error(`Art guard: unregistered bundled image ${label} (${hash})`);
  }
  if (matches.some(a => a.status === 'internal-review')) {
    throw new Error(`Art guard: bundled image ${label} is still internal-review in the manifest`);
  }
  if (matches.every(a => a.status && a.status !== 'approved')) {
    throw new Error(`Art guard: bundled image ${label} is not approved`);
  }
}

export function artGuardPlugin() {
  let assets = [];
  const manifestByPath = new Map();

  return {
    name: 'ironwinter-art-guard',
    apply: 'build',
    buildStart() {
      const manifest = JSON.parse(readFileSync(resolve(repoRoot, 'assets/manifest.json'), 'utf8'));
      assets = manifest.assets;
      manifestByPath.clear();
      for (const asset of assets) manifestByPath.set(asset.path, asset);
    },
    load(id) {
      if (!id.includes('/src/') || !/\.(webp|png|svg|gif)$/i.test(id)) return null;
      if (!existsSync(id)) return null;
      const path = relPath(id);
      const entry = manifestByPath.get(path);
      const hash = digest(readFileSync(id));
      if (!entry) {
        if (/\.(webp|png)$/i.test(id)) {
          throw new Error(`Art guard: ${path} is not registered in assets/manifest.json`);
        }
        return null;
      }
      if (isProjectOwned(entry)) return null;
      if (entry.sha256 && entry.sha256 !== hash) {
        throw new Error(`Art guard: ${path} hash ${hash} does not match manifest ${entry.sha256}`);
      }
      if (entry.status === 'internal-review') {
        throw new Error(`Art guard: ${path} is internal-review and cannot ship`);
      }
      if (entry.status && entry.status !== 'approved') {
        throw new Error(`Art guard: ${path} status ${entry.status} blocks the build`);
      }
      return null;
    },
    generateBundle(_options, bundle) {
      for (const item of Object.values(bundle)) {
        if (item.type === 'asset' && /\.(webp|png|gif|svg)$/i.test(item.fileName)) {
          const buf = typeof item.source === 'string' ? Buffer.from(item.source) : Buffer.from(item.source);
          assertBundledHash(digest(buf), item.fileName, assets);
        }
        if (item.type === 'asset' && item.fileName.endsWith('.css') && typeof item.source === 'string') {
          for (const match of item.source.matchAll(/url\(data:image\/[^;]+;base64,([^)]+)\)/g)) {
            assertBundledHash(digest(Buffer.from(match[1], 'base64')), `inline in ${item.fileName}`, assets);
          }
        }
      }
    },
  };
}