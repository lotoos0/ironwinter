#!/usr/bin/env node
// INFRA-01A: classify CI scope from the last successful push baseline, and
// decide the foundation gate. Allowlist only; anything else is full CI.
import { spawnSync } from 'node:child_process';
import { appendFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const SCOPES = new Set(['docs', 'frontend', 'full']);
const GIT_MAX_BUFFER = 64 * 1024 * 1024;
const LOCKFILES = new Set([
  'package-lock.json',
  'pnpm-lock.yaml',
  'yarn.lock',
  'npm-shrinkwrap.json',
  'bun.lockb',
  'bun.lock',
]);

export function classifyPath(filePath) {
  const path = String(filePath || '');
  if (!path || path.includes('\0') || path.includes('\\')) return 'full';
  if (path === 'docs' || path.startsWith('docs/')) return 'docs';
  if (!path.includes('/') && path.endsWith('.md')) return 'docs';
  if (path.startsWith('apps/web/src/api/') || path === 'apps/web/src/api') return 'full';
  if (path.startsWith('apps/web/src/')) return 'frontend';
  if (path === 'apps/web/index.html' || path === 'apps/web/showcase.html') return 'frontend';
  if (path.startsWith('apps/web/public/')) return 'frontend';
  if (path === 'apps/web/vite.config.ts' || path === 'apps/web/tsconfig.json') return 'frontend';
  if (path === 'tools/city-trial.test.mjs') return 'frontend';
  if (path.startsWith('tools/ui01/')) {
    const base = path.slice('tools/ui01/'.length).split('/').pop();
    if (base === 'package.json' || LOCKFILES.has(base)) return 'full';
    return 'frontend';
  }
  return 'full';
}

export function classifyPaths(paths) {
  if (!Array.isArray(paths) || paths.length === 0) return 'full';
  let sawFrontend = false;
  for (const path of paths) {
    const kind = classifyPath(path);
    if (kind === 'full') return 'full';
    if (kind === 'frontend') sawFrontend = true;
  }
  return sawFrontend ? 'frontend' : 'docs';
}

export function isAlwaysFullRef({ ref = '', refType = '', eventName = '' } = {}) {
  if (eventName === 'push' && (refType === 'tag' || ref.startsWith('refs/tags/'))) return true;
  if (ref === 'refs/heads/main' || ref === 'refs/heads/master') return true;
  if (ref.startsWith('refs/heads/release/')) return true;
  return false;
}

export function isEligibleBaselineRun(run, repository) {
  if (!run || typeof run !== 'object') return false;
  if (run.status !== 'completed' || run.conclusion !== 'success') return false;
  if (run.event !== 'push') return false;
  const repo = run.repository?.full_name;
  const head = run.head_repository;
  if (!repository || repo !== repository) return false;
  if (!head || head.full_name !== repository || head.fork === true) return false;
  if (typeof run.head_sha !== 'string' || !/^[0-9a-f]{40}$/i.test(run.head_sha)) return false;
  return true;
}

export function selectBaselineSha({ headSha, runs, repository, isAncestor, revList }) {
  if (!headSha || !Array.isArray(runs) || typeof isAncestor !== 'function') return null;
  const eligible = [];
  for (const run of runs) {
    if (!isEligibleBaselineRun(run, repository)) continue;
    if (run.head_sha === headSha) continue;
    if (!isAncestor(run.head_sha, headSha)) continue;
    eligible.push(run.head_sha);
  }
  if (eligible.length === 0) return null;
  const unique = [...new Set(eligible)];
  if (typeof revList === 'function') {
    const order = revList(headSha);
    if (!Array.isArray(order)) return null;
    for (const sha of order) {
      if (unique.includes(sha)) return sha;
    }
    return null;
  }
  return unique[0];
}

function allSkipped(results) {
  return results.every((result) => result === 'skipped');
}

function allSuccess(results) {
  return results.every((result) => result === 'success');
}

export function decideGate({
  scope,
  changes,
  web,
  backendStatic,
  shards,
  coverage,
} = {}) {
  if (changes !== 'success') {
    return { ok: false, reason: 'changes job must succeed' };
  }
  if (!SCOPES.has(scope)) {
    return { ok: false, reason: 'empty or unknown scope' };
  }
  const shardResults = Array.isArray(shards) ? shards : [];
  if (shardResults.length !== 6) {
    return { ok: false, reason: 'gate requires six backend shard results' };
  }
  const backendJobs = [backendStatic, ...shardResults, coverage];
  if (scope === 'full') {
    if (web === 'success' && allSuccess(backendJobs)) return { ok: true, reason: 'full' };
    return {
      ok: false,
      reason: 'full scope requires web, backend static, every shard and coverage success',
    };
  }
  if (scope === 'frontend') {
    if (web === 'success' && allSkipped(backendJobs)) return { ok: true, reason: 'frontend' };
    return { ok: false, reason: 'frontend scope requires web success and backend skipped' };
  }
  if (web === 'skipped' && allSkipped(backendJobs)) return { ok: true, reason: 'docs' };
  return { ok: false, reason: 'docs scope requires web and backend skipped' };
}

export function checkMarkdownBuffer(buffer, path) {
  let text;
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(buffer);
  } catch {
    return `${path}: not valid UTF-8`;
  }
  for (const line of text.split(/\r?\n/)) {
    if (line.startsWith('<<<<<<< ') || line.startsWith('>>>>>>> ')) {
      return `${path}: merge conflict marker`;
    }
  }
  return null;
}

function git(cwd, args, { allowFail = false } = {}) {
  const result = spawnSync('git', args, { cwd, encoding: 'utf8', maxBuffer: GIT_MAX_BUFFER });
  if (result.error) throw result.error;
  if (result.status !== 0 && !allowFail) {
    throw new Error(`git ${args.join(' ')} failed: ${result.stderr || result.stdout}`);
  }
  return result;
}

export function isShallowRepository(cwd) {
  const result = git(cwd, ['rev-parse', '--is-shallow-repository']);
  return result.stdout.trim() === 'true';
}

export function gitIsAncestor(cwd, maybeAncestor, headSha) {
  const result = git(cwd, ['merge-base', '--is-ancestor', maybeAncestor, headSha], { allowFail: true });
  if (result.status === 0) return true;
  return false;
}

export function gitRevList(cwd, headSha) {
  const result = git(cwd, ['rev-list', headSha]);
  return result.stdout.split('\n').map((line) => line.trim()).filter(Boolean);
}

export function diffPaths(cwd, baselineSha, headSha) {
  const result = spawnSync(
    'git',
    ['diff', '--no-renames', '--name-only', '-z', baselineSha, headSha],
    { cwd, maxBuffer: GIT_MAX_BUFFER },
  );
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`git diff failed: ${result.stderr?.toString() || ''}`);
  }
  const raw = result.stdout;
  const text = Buffer.isBuffer(raw) ? raw.toString('utf8') : String(raw);
  const parts = text.split('\0');
  if (parts.length && parts[parts.length - 1] === '') parts.pop();
  return parts;
}

export function changedMarkdownErrors(cwd, paths) {
  const errors = [];
  for (const path of paths) {
    if (!path.endsWith('.md')) continue;
    const listed = git(cwd, ['cat-file', '-e', `HEAD:${path}`], { allowFail: true });
    if (listed.status !== 0) continue;
    const show = spawnSync('git', ['show', `HEAD:${path}`], { cwd, maxBuffer: GIT_MAX_BUFFER });
    if (show.status !== 0) {
      errors.push(`${path}: unable to read`);
      continue;
    }
    const error = checkMarkdownBuffer(show.stdout, path);
    if (error) errors.push(error);
  }
  return errors;
}

export async function fetchSuccessfulPushRuns({
  repository,
  token,
  workflowFile = 'ci.yml',
  fetchImpl = fetch,
  apiBase = 'https://api.github.com',
} = {}) {
  if (!repository || !token) throw new Error('missing repository or token');
  const runs = [];
  let url = `${apiBase}/repos/${repository}/actions/workflows/${workflowFile}/runs?event=push&status=success&per_page=100`;
  for (let page = 0; page < 30 && url; page += 1) {
    const response = await fetchImpl(url, {
      headers: {
        Accept: 'application/vnd.github+json',
        Authorization: `Bearer ${token}`,
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'ironwinter-ci-scope',
      },
    });
    if (!response.ok) throw new Error(`Actions API HTTP ${response.status}`);
    let body;
    try {
      body = await response.json();
    } catch {
      throw new Error('Actions API parse failure');
    }
    if (!body || !Array.isArray(body.workflow_runs)) throw new Error('Actions API parse failure');
    runs.push(...body.workflow_runs);
    const link = response.headers.get('link') || '';
    const next = /<([^>]+)>;\s*rel="next"/.exec(link);
    url = next ? next[1] : null;
  }
  return runs;
}

export async function resolveScope({
  cwd = process.cwd(),
  headSha,
  ref = '',
  refType = '',
  eventName = '',
  repository = '',
  runs,
  fetchRuns,
  shallow,
} = {}) {
  const resolvedHead = headSha || git(cwd, ['rev-parse', 'HEAD']).stdout.trim();
  if (isAlwaysFullRef({ ref, refType, eventName })) {
    return { scope: 'full', baseline: null, paths: [], reason: 'protected ref' };
  }
  const isShallow = shallow ?? isShallowRepository(cwd);
  if (isShallow) return { scope: 'full', baseline: null, paths: [], reason: 'shallow history' };

  let runList = runs;
  if (!runList) {
    try {
      runList = await fetchRuns();
    } catch {
      return { scope: 'full', baseline: null, paths: [], reason: 'baseline API failure' };
    }
  }
  if (!Array.isArray(runList)) {
    return { scope: 'full', baseline: null, paths: [], reason: 'baseline parse failure' };
  }

  let baseline;
  try {
    baseline = selectBaselineSha({
      headSha: resolvedHead,
      runs: runList,
      repository,
      isAncestor: (sha, head) => gitIsAncestor(cwd, sha, head),
      revList: (head) => gitRevList(cwd, head),
    });
  } catch {
    return { scope: 'full', baseline: null, paths: [], reason: 'ancestry failure' };
  }
  // A successful run is a valid baseline by induction: that run already
  // validated every change since its own baseline, so the remaining diff is
  // exactly the unvalidated work. Cancelled or failed runs are not baselines.
  if (!baseline) return { scope: 'full', baseline: null, paths: [], reason: 'no baseline' };

  let paths;
  try {
    paths = diffPaths(cwd, baseline, resolvedHead);
  } catch {
    return { scope: 'full', baseline, paths: [], reason: 'diff failure' };
  }
  return { scope: classifyPaths(paths), baseline, paths, reason: 'classified' };
}

function writeOutput(scope) {
  const output = process.env.GITHUB_OUTPUT;
  if (output) appendFileSync(output, `scope=${scope}\n`);
  process.stdout.write(`scope=${scope}\n`);
}

async function classifyCli() {
  const cwd = process.cwd();
  const result = await resolveScope({
    cwd,
    headSha: process.env.GITHUB_SHA || undefined,
    ref: process.env.GITHUB_REF || '',
    refType: process.env.GITHUB_REF_TYPE || '',
    eventName: process.env.GITHUB_EVENT_NAME || '',
    repository: process.env.GITHUB_REPOSITORY || '',
    fetchRuns: () => fetchSuccessfulPushRuns({
      repository: process.env.GITHUB_REPOSITORY,
      token: process.env.GITHUB_TOKEN,
    }),
  });
  process.stdout.write(`baseline=${result.baseline || ''}\nreason=${result.reason}\n`);
  if (result.paths.length) process.stdout.write(`paths=${result.paths.join(',')}\n`);
  const markdownErrors = changedMarkdownErrors(cwd, result.paths);
  if (markdownErrors.length) {
    for (const error of markdownErrors) process.stderr.write(`${error}\n`);
    process.exitCode = 1;
    writeOutput(result.scope);
    return;
  }
  writeOutput(result.scope);
}

function gateCli() {
  const decision = decideGate({
    scope: process.env.SCOPE || '',
    changes: process.env.CHANGES_RESULT || '',
    web: process.env.WEB_RESULT || '',
    backendStatic: process.env.BACKEND_STATIC_RESULT || '',
    shards: [
      process.env.BACKEND_SHARD_1_RESULT || '',
      process.env.BACKEND_SHARD_2_RESULT || '',
      process.env.BACKEND_SHARD_3_RESULT || '',
      process.env.BACKEND_SHARD_4_RESULT || '',
      process.env.BACKEND_SHARD_5_RESULT || '',
      process.env.BACKEND_SHARD_6_RESULT || '',
    ],
    coverage: process.env.BACKEND_COVERAGE_RESULT || '',
  });
  process.stdout.write(`${decision.ok ? 'pass' : 'fail'}: ${decision.reason}\n`);
  if (!decision.ok) process.exitCode = 1;
}

const invokedDirectly = process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url;
if (invokedDirectly) {
  const command = process.argv[2];
  if (command === 'classify') {
    classifyCli().catch((error) => {
      process.stderr.write(`${error?.stack || error}\n`);
      writeOutput('full');
    });
  } else if (command === 'gate') {
    gateCli();
  } else {
    process.stderr.write('usage: node tools/ci-scope.mjs classify|gate\n');
    process.exitCode = 1;
  }
}
