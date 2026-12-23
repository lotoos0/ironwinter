#!/usr/bin/env node
// INFRA-01B: deterministic pytest sharding, per-shard execution, and coverage proof.
import { spawnSync } from 'node:child_process';
import {
  existsSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
} from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export const SHARD_COUNT = 6;

export function fileOf(nodeid) {
  return String(nodeid).split('::')[0];
}

export function parseCollected(text) {
  const nodeids = [];
  const seen = new Set();
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line.includes('::') || line.startsWith('=')) continue;
    if (seen.has(line)) {
      throw new Error(`duplicate collected test: ${line}`);
    }
    seen.add(line);
    nodeids.push(line);
  }
  return nodeids;
}

export function loadTimes(payload) {
  if (!payload || typeof payload !== 'object') return {};
  const source = payload.times && typeof payload.times === 'object' ? payload.times : payload;
  const times = {};
  for (const [nodeid, value] of Object.entries(source)) {
    const seconds = Number(value);
    if (nodeid.includes('::') && Number.isFinite(seconds) && seconds >= 0) {
      times[nodeid] = seconds;
    }
  }
  return times;
}

export function medianTime(times) {
  const values = Object.values(times).filter((value) => Number.isFinite(value) && value >= 0);
  if (values.length === 0) return 1;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)];
}

export function timeOf(nodeid, times, fallback) {
  const value = times[nodeid];
  return Number.isFinite(value) && value >= 0 ? value : fallback;
}

function groupByFile(collected) {
  const files = [];
  const index = new Map();
  for (const nodeid of collected) {
    const file = fileOf(nodeid);
    if (!index.has(file)) {
      index.set(file, files.length);
      files.push({ file, nodeids: [] });
    }
    files[index.get(file)].nodeids.push(nodeid);
  }
  return files;
}

function splitFile(file, nodeids, times, fallback, limit) {
  const units = [];
  let chunk = [];
  let chunkTime = 0;
  let part = 1;
  for (const nodeid of nodeids) {
    const duration = timeOf(nodeid, times, fallback);
    if (chunk.length > 0 && chunkTime + duration > limit) {
      units.push({ name: `${file}#${part}`, nodeids: chunk, time: chunkTime });
      part += 1;
      chunk = [];
      chunkTime = 0;
    }
    chunk.push(nodeid);
    chunkTime += duration;
  }
  if (chunk.length > 0) {
    units.push({
      name: part === 1 ? file : `${file}#${part}`,
      nodeids: chunk,
      time: chunkTime,
    });
  }
  return units;
}

export function planShards(collected, times = {}, shardCount = SHARD_COUNT) {
  if (!Array.isArray(collected) || collected.length === 0) {
    throw new Error('collected test list is empty');
  }
  if (!Number.isInteger(shardCount) || shardCount < 1) {
    throw new Error('shard count must be a positive integer');
  }
  const fallback = medianTime(times);
  const total = collected.reduce((sum, nodeid) => sum + timeOf(nodeid, times, fallback), 0);
  const target = total / shardCount;
  const units = [];
  for (const group of groupByFile(collected)) {
    const fileTime = group.nodeids.reduce(
      (sum, nodeid) => sum + timeOf(nodeid, times, fallback),
      0,
    );
    if (fileTime <= target) {
      units.push({ name: group.file, nodeids: group.nodeids, time: fileTime });
    } else {
      units.push(...splitFile(group.file, group.nodeids, times, fallback, target * 0.85));
    }
  }
  units.sort((a, b) => b.time - a.time || a.name.localeCompare(b.name));

  const shards = Array.from({ length: shardCount }, (_, index) => ({
    shard: index + 1,
    nodeids: [],
    estimated_seconds: 0,
  }));
  for (const unit of units) {
    let best = 0;
    for (let i = 1; i < shards.length; i += 1) {
      if (
        shards[i].estimated_seconds < shards[best].estimated_seconds
        || (shards[i].estimated_seconds === shards[best].estimated_seconds && i < best)
      ) {
        best = i;
      }
    }
    shards[best].nodeids.push(...unit.nodeids);
    shards[best].estimated_seconds += unit.time;
  }

  const order = new Map(collected.map((nodeid, index) => [nodeid, index]));
  for (const shard of shards) {
    shard.nodeids.sort((a, b) => order.get(a) - order.get(b));
    shard.estimated_seconds = Number(shard.estimated_seconds.toFixed(3));
    shard.test_count = shard.nodeids.length;
  }

  const assigned = shards.flatMap((shard) => shard.nodeids);
  if (assigned.length !== collected.length || new Set(assigned).size !== collected.length) {
    throw new Error('shard plan does not cover the collected tests exactly once');
  }
  for (const nodeid of collected) {
    if (!assigned.includes(nodeid)) {
      throw new Error(`collected test missing from plan: ${nodeid}`);
    }
  }
  return {
    shard_count: shardCount,
    collected_count: collected.length,
    fallback_seconds: fallback,
    shards,
  };
}

function decodeXml(value) {
  return String(value || '')
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');
}

export function nodeidFromJunit(classname, name) {
  const parts = String(classname || '').split('.').filter(Boolean);
  if (parts.length < 2) throw new Error(`junit classname is not a test module: ${classname}`);
  const modulePath = `${parts[0]}/${parts[1]}.py`;
  if (parts.length === 2) return `${modulePath}::${name}`;
  return `${modulePath}::${parts.slice(2).join('::')}::${name}`;
}

export function parseJunitXml(text) {
  const ran = new Map();
  const nodeids = [];
  const source = String(text || '');
  const pattern = /<testcase\b([^>]*)\/>|<testcase\b([^>]*)>([\s\S]*?)<\/testcase>/g;
  let match;
  while ((match = pattern.exec(source))) {
    const attrs = match[1] || match[2] || '';
    const body = match[3] || '';
    const classname = /classname="([^"]*)"/.exec(attrs)?.[1];
    const name = /(?:^|\s)name="([^"]*)"/.exec(attrs)?.[1];
    const time = Number(/time="([^"]*)"/.exec(attrs)?.[1] || 0);
    if (!classname || !name) throw new Error('junit testcase missing classname or name');
    const nodeid = nodeidFromJunit(decodeXml(classname), decodeXml(name));
    let outcome = 'passed';
    if (/<skipped\b/.test(body)) outcome = 'skipped';
    else if (/<failure\b/.test(body)) outcome = 'failed';
    else if (/<error\b/.test(body)) outcome = 'error';
    nodeids.push(nodeid);
    if (!ran.has(nodeid)) {
      ran.set(nodeid, { outcome, duration: Number.isFinite(time) ? time : 0 });
    }
  }
  ran.nodeids = nodeids;
  return ran;
}

export function verifyCoverage({
  collected,
  shardReports,
  shardCount = SHARD_COUNT,
} = {}) {
  const errors = [];
  if (!Array.isArray(collected) || collected.length === 0) {
    return { ok: false, errors: ['collected test list is empty'] };
  }
  const collectedSet = new Set(collected);
  if (collectedSet.size !== collected.length) {
    errors.push('collected test list contains duplicates');
  }
  if (!shardReports || typeof shardReports !== 'object') {
    return { ok: false, errors: ['missing shard reports'] };
  }

  const seen = new Map();
  for (let shard = 1; shard <= shardCount; shard += 1) {
    const report = shardReports[shard] ?? shardReports[String(shard)];
    if (report == null) {
      errors.push(`missing shard result: ${shard}`);
      continue;
    }
    const nodeids = Array.isArray(report)
      ? report
      : Array.isArray(report.nodeids)
        ? report.nodeids
        : [...report.keys()];
    if (nodeids.length === 0) {
      errors.push(`shard ${shard} ran no tests`);
    }
    for (const nodeid of nodeids) {
      if (!collectedSet.has(nodeid)) {
        errors.push(`unknown test in shard ${shard}: ${nodeid}`);
      }
      if (seen.has(nodeid)) {
        errors.push(`duplicated test ${nodeid} in shards ${seen.get(nodeid)} and ${shard}`);
      } else {
        seen.set(nodeid, shard);
      }
    }
  }

  for (const nodeid of collected) {
    if (!seen.has(nodeid)) errors.push(`missing test: ${nodeid}`);
  }
  return {
    ok: errors.length === 0,
    errors,
    collected_count: collected.length,
    ran_count: seen.size,
  };
}

export function timesFromReports(shardReports) {
  const times = {};
  for (const report of Object.values(shardReports || {})) {
    const entries = report instanceof Map ? report.entries() : Object.entries(report || {});
    for (const [nodeid, info] of entries) {
      const duration = typeof info === 'number' ? info : Number(info?.duration);
      if (nodeid.includes('::') && Number.isFinite(duration) && duration >= 0) {
        times[nodeid] = Number(duration.toFixed(3));
      }
    }
  }
  return times;
}

function repoRoot(cwd = process.cwd()) {
  let current = resolve(cwd);
  for (let i = 0; i < 6; i += 1) {
    if (existsSync(join(current, 'apps/server/pyproject.toml'))) return current;
    const parent = dirname(current);
    if (parent === current) break;
    current = parent;
  }
  return resolve(cwd);
}

function serverDir(root) {
  return join(root, 'apps/server');
}

function readJson(path) {
  return JSON.parse(readFileSync(path, 'utf8'));
}

function writeJson(path, value) {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, `${JSON.stringify(value, null, 2)}\n`);
}

function collectTests(root) {
  const result = spawnSync(
    'uv',
    ['run', 'pytest', '--collect-only', '-q', '--disable-warnings'],
    { cwd: serverDir(root), encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 },
  );
  if (result.status !== 0) {
    throw new Error(`pytest collect failed: ${result.stderr || result.stdout}`);
  }
  return parseCollected(result.stdout);
}

function argValue(args, name, fallback = undefined) {
  const index = args.indexOf(name);
  if (index === -1) return fallback;
  return args[index + 1];
}

function planCli(args) {
  const root = repoRoot();
  const collectedPath = argValue(args, '--collected');
  const timesPath = argValue(args, '--times', join(root, 'tools/pytest-times.json'));
  const outPath = argValue(args, '--out', join(root, 'pytest-shard-plan.json'));
  const shardCount = Number(argValue(args, '--shards', String(SHARD_COUNT)));
  const collected = collectedPath
    ? parseCollected(readFileSync(collectedPath, 'utf8'))
    : collectTests(root);
  const times = existsSync(timesPath) ? loadTimes(readJson(timesPath)) : {};
  const plan = planShards(collected, times, shardCount);
  writeJson(outPath, plan);
  process.stdout.write(
    `planned ${plan.collected_count} tests across ${plan.shard_count} shards\n`,
  );
  for (const shard of plan.shards) {
    process.stdout.write(
      `shard ${shard.shard}: ${shard.test_count} tests, estimated ${shard.estimated_seconds}s\n`,
    );
  }
}

function runCli(args) {
  const root = repoRoot();
  const shard = Number(argValue(args, '--shard'));
  const planPath = argValue(args, '--plan', join(root, 'pytest-shard-plan.json'));
  if (!Number.isInteger(shard) || shard < 1) throw new Error('missing --shard');
  const plan = existsSync(planPath) ? readJson(planPath) : null;
  const selected = plan
    ? plan.shards.find((entry) => entry.shard === shard)
    : planShards(
      collectTests(root),
      existsSync(join(root, 'tools/pytest-times.json'))
        ? loadTimes(readJson(join(root, 'tools/pytest-times.json')))
        : {},
      SHARD_COUNT,
    ).shards.find((entry) => entry.shard === shard);
  if (!selected) throw new Error(`shard ${shard} is not in the plan`);
  if (selected.nodeids.length === 0) throw new Error(`shard ${shard} has no tests`);

  const junit = argValue(args, '--junitxml', join(serverDir(root), `shard-${shard}.xml`));
  mkdirSync(dirname(junit), { recursive: true });
  const pytestArgs = [
    'run',
    'pytest',
    '-q',
    '--durations=30',
    `--junit-xml=${junit}`,
    ...selected.nodeids,
  ];
  const result = spawnSync('uv', pytestArgs, {
    cwd: serverDir(root),
    encoding: 'utf8',
    stdio: 'inherit',
    maxBuffer: 16 * 1024 * 1024,
  });
  process.exitCode = result.status === null ? 1 : result.status;
}

function loadShardReports(dir, shardCount) {
  const reports = {};
  for (let shard = 1; shard <= shardCount; shard += 1) {
    const candidates = [
      join(dir, `shard-${shard}.xml`),
      join(dir, `backend-shard-${shard}`, `shard-${shard}.xml`),
      join(dir, `shard-${shard}`, `shard-${shard}.xml`),
    ];
    const found = candidates.find((path) => existsSync(path));
    if (!found) continue;
    reports[shard] = parseJunitXml(readFileSync(found, 'utf8'));
  }
  return reports;
}

function verifyCli(args) {
  const root = repoRoot();
  const collectedPath = argValue(args, '--collected');
  const reportsDir = argValue(args, '--reports', join(root, 'shard-reports'));
  const shardCount = Number(argValue(args, '--shards', String(SHARD_COUNT)));
  const collected = collectedPath
    ? parseCollected(readFileSync(collectedPath, 'utf8'))
    : collectTests(root);
  const reports = loadShardReports(reportsDir, shardCount);
  const result = verifyCoverage({ collected, shardReports: reports, shardCount });
  if (!result.ok) {
    for (const error of result.errors) process.stderr.write(`${error}\n`);
    process.stderr.write(
      `coverage failed: collected ${result.collected_count}, ran ${result.ran_count}\n`,
    );
    process.exitCode = 1;
    return;
  }
  process.stdout.write(
    `coverage ok: ${result.ran_count} tests ran exactly once across ${shardCount} shards\n`,
  );
}

function timesCli(args) {
  const root = repoRoot();
  const reportsDir = argValue(args, '--reports', join(root, 'shard-reports'));
  const outPath = argValue(args, '--out', join(root, 'tools/pytest-times.json'));
  const shardCount = Number(argValue(args, '--shards', String(SHARD_COUNT)));
  const reports = loadShardReports(reportsDir, shardCount);
  const missing = [];
  for (let shard = 1; shard <= shardCount; shard += 1) {
    if (!reports[shard]) missing.push(shard);
  }
  if (missing.length) {
    throw new Error(`missing shard reports: ${missing.join(', ')}`);
  }
  const times = timesFromReports(reports);
  writeJson(outPath, {
    version: 1,
    unit: 'seconds',
    source: 'Per-test durations from pytest JUnit XML shard artifacts.',
    measured_count: Object.keys(times).length,
    times,
  });
  process.stdout.write(`wrote ${Object.keys(times).length} test times to ${outPath}\n`);
}

function usage() {
  process.stderr.write(
    'usage: node tools/pytest-shard.mjs plan|run|verify|times [options]\n',
  );
  process.exitCode = 1;
}

const invokedDirectly = process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url;
if (invokedDirectly) {
  const command = process.argv[2];
  const args = process.argv.slice(3);
  try {
    if (command === 'plan') planCli(args);
    else if (command === 'run') runCli(args);
    else if (command === 'verify') verifyCli(args);
    else if (command === 'times') timesCli(args);
    else usage();
  } catch (error) {
    process.stderr.write(`${error?.stack || error}\n`);
    process.exitCode = 1;
  }
}
