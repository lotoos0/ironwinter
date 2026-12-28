// Copy city-trial artwork and UI kit runtime assets into a classic base checkout before build.
import {cpSync, mkdirSync} from 'node:fs';

export function syncArtPack(baseRoot) {
  const dirs = [
    'apps/web/src/city-trial/sprites',
    'apps/web/src/city-trial/terrain',
    'apps/web/src/art/kit/runtime',
  ];
  for (const rel of dirs) {
    mkdirSync(`${baseRoot}/${rel.replace(/\/[^/]+$/, '')}`, {recursive: true});
    cpSync(rel, `${baseRoot}/${rel}`, {recursive: true, force: true});
  }
}