import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import {
  classifyPath,
  classifyPaths,
  decideGate,
  isAlwaysFullRef,
  resolveScope,
  checkMarkdownBuffer,
  diffPaths,
  changedMarkdownErrors,
} from './ci-scope.mjs';

const REPO = 'lotoos0/ironwinter';

function git(cwd, args) {
  const result = spawnSync('git', args, { cwd, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return result.stdout.trim();
}

function initRepo() {
  const cwd = mkdtempSync(join(tmpdir(), 'ci-scope-'));
  git(cwd, ['init']);
  git(cwd, ['config', 'user.email', 'ci@example.test']);
  git(cwd, ['config', 'user.name', 'CI']);
  git(cwd, ['config', 'commit.gpgsign', 'false']);
  git(cwd, ['config', 'core.hooksPath', '/dev/null']);
  git(cwd, ['checkout', '-b', 'work']);
  return cwd;
}

function commitFile(cwd, relativePath, contents, message) {
  const full = join(cwd, relativePath);
  mkdirSync(join(full, '..'), { recursive: true });
  writeFileSync(full, contents);
  git(cwd, ['add', '--', relativePath]);
  git(cwd, ['commit', '-m', message]);
  return git(cwd, ['rev-parse', 'HEAD']);
}

function successRun(sha, extra = {}) {
  return {
    status: 'completed',
    conclusion: 'success',
    event: 'push',
    head_sha: sha,
    repository: { full_name: REPO },
    head_repository: { full_name: REPO, fork: false },
    ...extra,
  };
}

async function scopeFor(cwd, runs, env = {}) {
  return resolveScope({
    cwd,
    repository: REPO,
    runs: env.runs === undefined && env.fetchRuns ? undefined : runs,
    ref: env.ref ?? 'refs/heads/work',
    refType: env.refType ?? 'branch',
    eventName: env.eventName ?? 'push',
    fetchRuns: env.fetchRuns,
    shallow: env.shallow,
  });
}

test('allowlist classifies docs, frontend and full paths', () => {
  assert.equal(classifyPath('docs/TESTING.md'), 'docs');
  assert.equal(classifyPath('README.md'), 'docs');
  assert.equal(classifyPath('apps/web/src/main.tsx'), 'frontend');
  assert.equal(classifyPath('apps/web/src/api/schema.d.ts'), 'full');
  assert.equal(classifyPath('apps/web/openapi.json'), 'full');
  assert.equal(classifyPath('apps/web/index.html'), 'frontend');
  assert.equal(classifyPath('apps/web/vite.config.ts'), 'frontend');
  assert.equal(classifyPath('tools/ui01/pack.mjs'), 'frontend');
  assert.equal(classifyPath('tools/ui01/package.json'), 'full');
  assert.equal(classifyPath('tools/city-trial.test.mjs'), 'frontend');
  assert.equal(classifyPath('tools/ci-scope.mjs'), 'full');
  assert.equal(classifyPath('.github/workflows/ci.yml'), 'full');
  assert.equal(classifyPath('pnpm-lock.yaml'), 'full');
  assert.equal(classifyPaths([]), 'full');
  assert.equal(classifyPaths(['docs/A.md', 'apps/web/src/main.tsx']), 'frontend');
  assert.equal(classifyPaths(['docs/A.md', 'apps/server/app/main.py']), 'full');
});

test('protected refs always require full CI', () => {
  assert.equal(isAlwaysFullRef({ ref: 'refs/heads/main', refType: 'branch', eventName: 'push' }), true);
  assert.equal(isAlwaysFullRef({ ref: 'refs/heads/release/1.0', refType: 'branch', eventName: 'push' }), true);
  assert.equal(isAlwaysFullRef({ ref: 'refs/tags/v1.0.0', refType: 'tag', eventName: 'push' }), true);
  assert.equal(isAlwaysFullRef({ ref: 'refs/heads/work', refType: 'branch', eventName: 'push' }), false);
});

test('docs-only, frontend-only, mixed, backend, contract, lockfile, workflow and unknown path', async () => {
  const cwd = initRepo();
  try {
    const base = commitFile(cwd, 'README.md', 'base\n', 'base');
    const runs = [successRun(base)];

    commitFile(cwd, 'docs/TESTING.md', 'docs\n', 'docs');
    assert.equal((await scopeFor(cwd, runs)).scope, 'docs');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, 'apps/web/src/main.tsx', 'export {}\n', 'frontend');
    assert.equal((await scopeFor(cwd, runs)).scope, 'frontend');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, 'docs/TESTING.md', 'docs\n', 'docs');
    commitFile(cwd, 'apps/web/src/main.tsx', 'export {}\n', 'frontend');
    assert.equal((await scopeFor(cwd, runs)).scope, 'frontend');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, 'apps/server/app/main.py', 'print(1)\n', 'backend');
    assert.equal((await scopeFor(cwd, runs)).scope, 'full');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, 'apps/web/src/api/schema.d.ts', 'export {}\n', 'contract');
    assert.equal((await scopeFor(cwd, runs)).scope, 'full');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, 'pnpm-lock.yaml', 'lock\n', 'lockfile');
    assert.equal((await scopeFor(cwd, runs)).scope, 'full');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, '.github/workflows/ci.yml', 'name: x\n', 'workflow');
    assert.equal((await scopeFor(cwd, runs)).scope, 'full');

    git(cwd, ['reset', '--hard', base]);
    commitFile(cwd, 'mystery.bin', '???\n', 'unknown');
    assert.equal((await scopeFor(cwd, runs)).scope, 'full');
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('rename from backend to docs and deletion stay full', async () => {
  const cwd = initRepo();
  try {
    commitFile(cwd, 'apps/server/app/main.py', 'print(1)\n', 'backend');
    const base = git(cwd, ['rev-parse', 'HEAD']);
    mkdirSync(join(cwd, 'docs'), { recursive: true });
    git(cwd, ['mv', 'apps/server/app/main.py', 'docs/moved.md']);
    git(cwd, ['commit', '-m', 'rename']);
    const renamed = await scopeFor(cwd, [successRun(base)]);
    assert.equal(renamed.scope, 'full');
    assert.ok(renamed.paths.includes('apps/server/app/main.py'));
    assert.ok(renamed.paths.includes('docs/moved.md'));

    git(cwd, ['reset', '--hard', base]);
    git(cwd, ['rm', 'apps/server/app/main.py']);
    git(cwd, ['commit', '-m', 'delete']);
    assert.equal((await scopeFor(cwd, [successRun(base)])).scope, 'full');
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('missing baseline, API failure, non-ancestor, main, release and tag are full', async () => {
  const cwd = initRepo();
  try {
    const base = commitFile(cwd, 'README.md', 'base\n', 'base');
    commitFile(cwd, 'docs/TESTING.md', 'docs\n', 'docs');

    assert.equal((await scopeFor(cwd, [])).scope, 'full');
    assert.equal((await scopeFor(cwd, null, {
      fetchRuns: async () => { throw new Error('network'); },
    })).scope, 'full');

    git(cwd, ['checkout', '-b', 'side']);
    const side = commitFile(cwd, 'docs/SIDE.md', 'side\n', 'side');
    git(cwd, ['checkout', 'work']);
    const orphan = await resolveScope({
      cwd,
      repository: REPO,
      runs: [successRun(side)],
      ref: 'refs/heads/work',
      refType: 'branch',
      eventName: 'push',
    });
    assert.equal(orphan.scope, 'full');

    assert.equal((await scopeFor(cwd, [successRun(base)], { ref: 'refs/heads/main' })).scope, 'full');
    assert.equal((await scopeFor(cwd, [successRun(base)], { ref: 'refs/heads/release/1' })).scope, 'full');
    assert.equal((await scopeFor(cwd, [successRun(base)], {
      ref: 'refs/tags/v1',
      refType: 'tag',
    })).scope, 'full');
    assert.equal((await scopeFor(cwd, [successRun(base)], { shallow: true })).scope, 'full');
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('cancelled or failed backend then docs stays full; green backend then docs is docs', async () => {
  const cwd = initRepo();
  try {
    const green = commitFile(cwd, 'README.md', 'base\n', 'base');
    const backend = commitFile(cwd, 'apps/server/app/main.py', 'print(1)\n', 'backend');
    commitFile(cwd, 'docs/TESTING.md', 'docs\n', 'docs');

    const cancelled = await scopeFor(cwd, [
      successRun(green),
      { ...successRun(backend), conclusion: 'cancelled', status: 'completed' },
    ]);
    assert.equal(cancelled.scope, 'full');

    const failed = await scopeFor(cwd, [
      successRun(green),
      { ...successRun(backend), conclusion: 'failure', status: 'completed' },
    ]);
    assert.equal(failed.scope, 'full');

    const afterGreen = await scopeFor(cwd, [successRun(green), successRun(backend)]);
    assert.equal(afterGreen.scope, 'docs');
    assert.equal(afterGreen.baseline, backend);
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('fork and pull_request runs are not baselines', async () => {
  const cwd = initRepo();
  try {
    const base = commitFile(cwd, 'README.md', 'base\n', 'base');
    commitFile(cwd, 'docs/TESTING.md', 'docs\n', 'docs');
    const fork = await scopeFor(cwd, [successRun(base, {
      head_repository: { full_name: 'other/ironwinter', fork: true },
    })]);
    assert.equal(fork.scope, 'full');
    const pr = await scopeFor(cwd, [successRun(base, { event: 'pull_request' })]);
    assert.equal(pr.scope, 'full');
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

const skippedShards = ['skipped', 'skipped', 'skipped', 'skipped', 'skipped', 'skipped'];
const successShards = ['success', 'success', 'success', 'success', 'success', 'success'];

function fullGate(overrides = {}) {
  return decideGate({
    scope: 'full',
    changes: 'success',
    web: 'success',
    backendStatic: 'success',
    shards: successShards,
    coverage: 'success',
    ...overrides,
  });
}

test('gate rejects failure, cancelled, unexpected skip and empty scope', () => {
  assert.equal(fullGate().ok, true);
  assert.equal(decideGate({
    scope: 'frontend',
    changes: 'success',
    web: 'success',
    backendStatic: 'skipped',
    shards: skippedShards,
    coverage: 'skipped',
  }).ok, true);
  assert.equal(decideGate({
    scope: 'docs',
    changes: 'success',
    web: 'skipped',
    backendStatic: 'skipped',
    shards: skippedShards,
    coverage: 'skipped',
  }).ok, true);

  assert.equal(fullGate({ shards: ['success', 'success', 'failure', 'success', 'success', 'success'] }).ok, false);
  assert.equal(fullGate({ web: 'cancelled' }).ok, false);
  assert.equal(fullGate({ changes: 'cancelled', web: 'skipped', backendStatic: 'skipped', shards: skippedShards, coverage: 'skipped' }).ok, false);
  assert.equal(decideGate({
    scope: 'docs',
    changes: 'success',
    web: 'skipped',
    backendStatic: 'success',
    shards: skippedShards,
    coverage: 'skipped',
  }).ok, false);
  assert.equal(decideGate({
    scope: 'frontend',
    changes: 'success',
    web: 'skipped',
    backendStatic: 'skipped',
    shards: skippedShards,
    coverage: 'skipped',
  }).ok, false);
  assert.equal(fullGate({ coverage: 'skipped' }).ok, false);
  assert.equal(fullGate({ backendStatic: 'skipped' }).ok, false);
  assert.equal(fullGate({ shards: ['success', 'success', 'success', 'success', 'success', 'cancelled'] }).ok, false);
  assert.equal(fullGate({ shards: ['success', 'success', 'success', 'success', 'success', 'skipped'] }).ok, false);
  assert.equal(fullGate({ shards: ['success', 'success', 'timed_out', 'success', 'success', 'success'] }).ok, false);
  assert.equal(fullGate({ shards: ['success', 'success', 'success'] }).ok, false);
  assert.equal(decideGate({
    scope: '',
    changes: 'success',
    web: 'skipped',
    backendStatic: 'skipped',
    shards: skippedShards,
    coverage: 'skipped',
  }).ok, false);
  assert.equal(fullGate({ scope: 'mystery' }).ok, false);
});

test('markdown must be UTF-8 without conflict markers', () => {
  assert.equal(checkMarkdownBuffer(Buffer.from('ok\n', 'utf8'), 'docs/A.md'), null);
  assert.match(checkMarkdownBuffer(Buffer.from([0xff, 0xfe, 0xfd]), 'docs/A.md'), /UTF-8/);
  assert.match(checkMarkdownBuffer(Buffer.from('<<<<<<< HEAD\n', 'utf8'), 'docs/A.md'), /conflict/);
});

test('backslash in a path is full and is not normalised to docs', () => {
  assert.equal(classifyPath('docs\\evil.py'), 'full');
});

test('diffPaths keeps a leading space so docs is not inferred', async () => {
  const cwd = initRepo();
  try {
    const base = commitFile(cwd, 'README.md', 'base\n', 'base');
    commitFile(cwd, ' docs/x.py', 'print(1)\n', 'spaced');
    const paths = diffPaths(cwd, base, git(cwd, ['rev-parse', 'HEAD']));
    assert.deepEqual(paths, [' docs/x.py']);
    assert.equal((await scopeFor(cwd, [successRun(base)])).scope, 'full');
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('markdown heading underline is not treated as a conflict marker', () => {
  assert.equal(checkMarkdownBuffer(Buffer.from('Title\n=======\n', 'utf8'), 'docs/A.md'), null);
  assert.match(checkMarkdownBuffer(Buffer.from('>>>>>>> branch\n', 'utf8'), 'docs/A.md'), /conflict/);
});

test('changedMarkdownErrors reads Markdown larger than the default 1 MiB buffer', () => {
  const cwd = initRepo();
  try {
    const body = `${'a'.repeat(1024 * 1024 + 64)}\n`;
    commitFile(cwd, 'docs/PROGRESS_ARCHIVE.md', body, 'large docs');
    assert.deepEqual(changedMarkdownErrors(cwd, ['docs/PROGRESS_ARCHIVE.md']), []);
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});
