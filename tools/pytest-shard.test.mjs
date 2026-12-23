import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
import {
  parseCollected,
  planShards,
  parseJunitXml,
  verifyCoverage,
  timesFromReports,
  SHARD_COUNT,
} from './pytest-shard.mjs';

function collectedFixture() {
  return [
    'tests/test_alpha.py::test_one',
    'tests/test_alpha.py::test_two',
    'tests/test_beta.py::test_slow',
    'tests/test_gamma.py::test_fast',
    'tests/test_delta.py::test_new',
  ];
}

test('plan keeps files together, preserves order, and covers every test once', () => {
  const collected = collectedFixture();
  const times = {
    'tests/test_alpha.py::test_one': 4,
    'tests/test_alpha.py::test_two': 4,
    'tests/test_beta.py::test_slow': 20,
    'tests/test_gamma.py::test_fast': 1,
  };
  const plan = planShards(collected, times, 3);
  const assigned = plan.shards.flatMap((shard) => shard.nodeids);
  assert.equal(assigned.length, collected.length);
  assert.deepEqual([...assigned].sort(), [...collected].sort());
  assert.equal(new Set(assigned).size, collected.length);

  const alphaShard = plan.shards.find((shard) => shard.nodeids.includes('tests/test_alpha.py::test_one'));
  assert.ok(alphaShard.nodeids.includes('tests/test_alpha.py::test_two'));
  for (const shard of plan.shards) {
    const indexes = shard.nodeids.map((nodeid) => collected.indexOf(nodeid));
    assert.deepEqual(indexes, [...indexes].sort((a, b) => a - b));
  }
});

test('new test with no known time lands in exactly one shard', () => {
  const collected = collectedFixture();
  const times = {
    'tests/test_alpha.py::test_one': 4,
    'tests/test_alpha.py::test_two': 4,
    'tests/test_beta.py::test_slow': 20,
    'tests/test_gamma.py::test_fast': 1,
  };
  const plan = planShards(collected, times, SHARD_COUNT);
  const homes = plan.shards.filter((shard) => shard.nodeids.includes('tests/test_delta.py::test_new'));
  assert.equal(homes.length, 1);
  const assigned = plan.shards.flatMap((shard) => shard.nodeids);
  assert.equal(assigned.filter((nodeid) => nodeid === 'tests/test_delta.py::test_new').length, 1);
});

test('a file heavier than one shard target is split without dropping tests', () => {
  const collected = [
    'tests/test_heavy.py::test_a',
    'tests/test_heavy.py::test_b',
    'tests/test_heavy.py::test_c',
    'tests/test_light.py::test_d',
  ];
  const times = {
    'tests/test_heavy.py::test_a': 10,
    'tests/test_heavy.py::test_b': 10,
    'tests/test_heavy.py::test_c': 10,
    'tests/test_light.py::test_d': 1,
  };
  const plan = planShards(collected, times, 3);
  const assigned = plan.shards.flatMap((shard) => shard.nodeids);
  assert.deepEqual([...assigned].sort(), [...collected].sort());
  const heavyHomes = new Set(
    collected
      .filter((nodeid) => nodeid.startsWith('tests/test_heavy.py'))
      .map((nodeid) => plan.shards.find((shard) => shard.nodeids.includes(nodeid)).shard),
  );
  assert.ok(heavyHomes.size >= 2);
});

test('verify rejects a missing shard, duplicated test, missing test and unknown test', () => {
  const collected = collectedFixture();
  const complete = {
    1: ['tests/test_alpha.py::test_one', 'tests/test_alpha.py::test_two'],
    2: ['tests/test_beta.py::test_slow'],
    3: ['tests/test_gamma.py::test_fast', 'tests/test_delta.py::test_new'],
  };
  assert.equal(verifyCoverage({ collected, shardReports: complete, shardCount: 3 }).ok, true);

  const missingShard = { 1: complete[1], 2: complete[2] };
  const missingShardResult = verifyCoverage({ collected, shardReports: missingShard, shardCount: 3 });
  assert.equal(missingShardResult.ok, false);
  assert.match(missingShardResult.errors.join('\n'), /missing shard result: 3/);

  const duplicated = {
    ...complete,
    3: [...complete[3], 'tests/test_beta.py::test_slow'],
  };
  const duplicatedResult = verifyCoverage({ collected, shardReports: duplicated, shardCount: 3 });
  assert.equal(duplicatedResult.ok, false);
  assert.match(duplicatedResult.errors.join('\n'), /duplicated test/);

  const missingTest = {
    1: complete[1],
    2: complete[2],
    3: ['tests/test_gamma.py::test_fast'],
  };
  const missingTestResult = verifyCoverage({ collected, shardReports: missingTest, shardCount: 3 });
  assert.equal(missingTestResult.ok, false);
  assert.match(missingTestResult.errors.join('\n'), /missing test: tests\/test_delta.py::test_new/);

  const unknown = {
    ...complete,
    2: [...complete[2], 'tests/test_ghost.py::test_missing'],
  };
  const unknownResult = verifyCoverage({ collected, shardReports: unknown, shardCount: 3 });
  assert.equal(unknownResult.ok, false);
  assert.match(unknownResult.errors.join('\n'), /unknown test/);
});

test('junit xml records passed, failed and skipped nodeids', () => {
  const xml = `<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="3">
<testcase classname="tests.test_a" name="test_ok" time="1.25" />
<testcase classname="tests.test_a" name="test_skip" time="0.02"><skipped type="pytest.skip" message="skip"/></testcase>
<testcase classname="tests.test_a" name="test_bad[raid]" time="0.4"><failure message="boom">boom</failure></testcase>
</testsuite></testsuites>`;
  const ran = parseJunitXml(xml);
  assert.deepEqual(ran.nodeids, [
    'tests/test_a.py::test_ok',
    'tests/test_a.py::test_skip',
    'tests/test_a.py::test_bad[raid]',
  ]);
  assert.equal(ran.get('tests/test_a.py::test_skip').outcome, 'skipped');
  assert.equal(timesFromReports({ 1: ran })['tests/test_a.py::test_ok'], 1.25);
});

test('verify fails when one shard XML lists the same test twice', () => {
  const xml = `<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="2">
<testcase classname="tests.test_alpha" name="test_one" time="1.0" />
<testcase classname="tests.test_alpha" name="test_one" time="1.1" />
</testsuite></testsuites>`;
  const parsed = parseJunitXml(xml);
  assert.deepEqual(parsed.nodeids, [
    'tests/test_alpha.py::test_one',
    'tests/test_alpha.py::test_one',
  ]);
  const result = verifyCoverage({
    collected: ['tests/test_alpha.py::test_one'],
    shardReports: { 1: parsed },
    shardCount: 1,
  });
  assert.equal(result.ok, false);
  assert.match(result.errors.join('\n'), /duplicated test tests\/test_alpha.py::test_one/);
});

test('verify CLI fails when a shard report file is absent', () => {
  const cwd = mkdtempSync(join(tmpdir(), 'pytest-shard-'));
  try {
    mkdirSync(join(cwd, 'apps/server'), { recursive: true });
    writeFileSync(join(cwd, 'apps/server/pyproject.toml'), '[project]\nname="x"\n');
    writeFileSync(join(cwd, 'collected.txt'), `${collectedFixture().join('\n')}\n`);
    mkdirSync(join(cwd, 'reports'), { recursive: true });
    writeFileSync(
      join(cwd, 'reports/shard-1.xml'),
      '<testsuites><testsuite><testcase classname="tests.test_alpha" name="test_one" time="1" /></testsuite></testsuites>\n',
    );
    const result = spawnSync(
      process.execPath,
      [
        join(process.cwd(), 'tools/pytest-shard.mjs'),
        'verify',
        '--collected',
        join(cwd, 'collected.txt'),
        '--reports',
        join(cwd, 'reports'),
        '--shards',
        '3',
      ],
      { cwd, encoding: 'utf8' },
    );
    assert.notEqual(result.status, 0);
    assert.match(`${result.stderr}${result.stdout}`, /missing shard result/);
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
});

test('parseCollected keeps nodeids and rejects duplicates', () => {
  assert.deepEqual(
    parseCollected('tests/test_a.py::test_one\n\n1196 tests collected in 1.00s\n'),
    ['tests/test_a.py::test_one'],
  );
  assert.throws(() => parseCollected('tests/test_a.py::test_one\ntests/test_a.py::test_one\n'), /duplicate/);
});
