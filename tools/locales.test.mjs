import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
test('Polish and English have identical nonempty translation keys', () => {
  const resources = JSON.parse(readFileSync(new URL('../apps/web/src/locales.json', import.meta.url)));
  assert.deepEqual(Object.keys(resources.en.translation).sort(), Object.keys(resources.pl.translation).sort());
  for (const locale of Object.values(resources)) for (const value of Object.values(locale.translation)) assert.ok(value.trim().length);
});
