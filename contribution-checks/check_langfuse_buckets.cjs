/**
 * Focused execution checks for Langfuse PR #17383.
 *
 * npm install --prefix /tmp/langfuse-review --ignore-scripts date-fns@3.6.0 typescript@5.9.3
 * NODE_PATH=/tmp/langfuse-review/node_modules node check_langfuse_buckets.cjs /path/to/fill-time-series-gaps.ts
 *
 * Executes the supplied TypeScript module, transpiled without changing its logic.
 * This does not run Langfuse's Vitest suite, type checks, database, or browser UI.
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const Module = require('node:module');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

if (process.argv[2] !== '--worker') {
  const source = path.resolve(process.argv[2]);
  const runs = ['UTC', 'Asia/Karachi', 'America/New_York'].map((timezone) => {
    const child = spawnSync(process.execPath, [__filename, '--worker', source], {
      encoding: 'utf8',
      env: { ...process.env, TZ: timezone },
    });
    if (child.error) throw child.error;
    if (!child.stdout.trim()) throw new Error(child.stderr || 'No worker output');
    return { timezone, status: child.status, ...JSON.parse(child.stdout) };
  });
  console.log(JSON.stringify({ source, runs }, null, 2));
  process.exitCode = runs.some((run) => run.status !== 0) ? 1 : 0;
} else {
  const ts = require('typescript');
  const source = process.argv[3];
  const compiled = ts.transpileModule(fs.readFileSync(source, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const loaded = new Module(source, module);
  loaded.paths = module.paths;
  loaded._compile(compiled, source);
  const { fillTimeSeriesGaps, fillCategoricalTimeSeriesGaps } = loaded.exports;

  const cases = [
    {
      name: 'two-month buckets ending May 31 in a leap year',
      from: new Date('2024-01-01T00:10:00Z'),
      to: new Date('2024-05-31T14:30:00Z'),
      interval: { count: 2, unit: 'month' },
      dates: [1, 2, 3, 4, 5].map((month) => new Date(Date.UTC(2024, month - 1, 1))),
      means: [10, 25, 45],
      sums: [10, 50, 90],
    },
    {
      name: 'two-year buckets spanning leap year 2024',
      from: new Date('2023-01-01T00:10:00Z'),
      to: new Date('2026-12-31T14:30:00Z'),
      interval: { count: 2, unit: 'year' },
      dates: [2023, 2024, 2025, 2026].map((year) => new Date(Date.UTC(year, 0, 1))),
      means: [15, 35],
      sums: [30, 70],
    },
    ...[
      { name: 'spring daylight-saving transition', month: 2, start: 8 },
      { name: 'fall daylight-saving transition', month: 10, start: 1 },
    ].map(({ name, month, start }) => ({
      name,
      from: new Date(2024, month, start, 0, 10),
      to: new Date(2024, month, start + 4, 14, 30),
      interval: { count: 2, unit: 'day' },
      dates: Array.from({ length: 5 }, (_, i) => new Date(2024, month, start + i)),
      means: [10, 25, 45],
      sums: [10, 50, 90],
    })),
  ];

  const results = [];
  for (const test of cases) {
    const numeric = test.dates.map((timestamp, i) => ({ timestamp, count: 10 * (i + 1) }));
    for (const kind of ['numeric', 'categorical']) {
      let actual;
      try {
        if (kind === 'numeric') {
          actual = fillTimeSeriesGaps(numeric, test.from, test.to, test.interval).map((row) => row.count);
          assert.deepEqual(actual, test.means);
        } else {
          const categories = numeric.flatMap((row) => [
            { ...row, category: 'a' },
            { ...row, category: 'b', count: row.count * 3 },
          ]);
          const output = fillCategoricalTimeSeriesGaps(categories, test.from, test.to, test.interval);
          actual = {};
          for (const [category, factor] of [['a', 1], ['b', 3]]) {
            actual[category] = output.filter((row) => row.category === category).map((row) => row.count);
            assert.deepEqual(actual[category], test.sums.map((count) => count * factor));
            assert.equal(
              actual[category].reduce((sum, count) => sum + count, 0),
              numeric.reduce((sum, row) => sum + row.count * factor, 0),
            );
          }
        }
        results.push({ name: test.name, kind, passed: true, actual });
      } catch (error) {
        results.push({ name: test.name, kind, passed: false, actual, error: error.message });
      }
    }
  }
  const passed = results.filter((result) => result.passed).length;
  console.log(JSON.stringify({ passed, total: results.length, results }));
  process.exitCode = passed === results.length ? 0 : 1;
}
