// Prints a summary of the usage statistics: `task telemetry:stats`, or
// `task telemetry:stats -- --local` for the database `task telemetry:dev` uses.
// With --sql "<statements>" (`task telemetry:sql`), prints their results instead.
//
// "Installs" counts distinct anonymous IDs. An ID belongs to one macOS user
// on one Mac, and events whose ID is "unknown" aren't counted as installs.

import { execFileSync } from 'node:child_process';

const INSTALLS = "COUNT(DISTINCT NULLIF(anonymous_id, 'unknown'))";
const LAST_30_DAYS = "received_at >= datetime('now', '-30 days')";

const QUERIES = [
  ['All events', `
    SELECT COUNT(*) AS events, ${INSTALLS} AS installs,
           MIN(received_at) AS first_utc, MAX(received_at) AS last_utc
    FROM events`],
  ['Launches per week, last 12 weeks (weeks start Monday)', `
    SELECT date(received_at, '-6 days', 'weekday 1') AS week_of,
           ${INSTALLS} AS installs, COUNT(*) AS launches
    FROM events
    WHERE event = 'app_launch' AND received_at >= date('now', '-84 days')
    GROUP BY week_of ORDER BY week_of DESC`],
  ['App versions launched, last 30 days', `
    SELECT app_version, ${INSTALLS} AS installs, COUNT(*) AS launches
    FROM events WHERE event = 'app_launch' AND ${LAST_30_DAYS}
    GROUP BY app_version ORDER BY installs DESC, launches DESC`],
  ['Architecture, last 30 days', `
    SELECT architecture, ${INSTALLS} AS installs, COUNT(*) AS launches
    FROM events WHERE event = 'app_launch' AND ${LAST_30_DAYS}
    GROUP BY architecture ORDER BY installs DESC`],
  ['macOS, last 30 days', `
    SELECT CASE macos_version WHEN '' THEN 'unknown'
             ELSE substr(macos_version, 1, instr(macos_version || '.', '.') - 1) END AS macos,
           ${INSTALLS} AS installs, COUNT(*) AS launches
    FROM events WHERE event = 'app_launch' AND ${LAST_30_DAYS}
    GROUP BY macos ORDER BY installs DESC`],
  ['Updates, last 90 days (started: version updated from; completed: version updated to)', `
    SELECT app_version,
           SUM(event = 'update_started') AS started,
           SUM(event = 'update_completed') AS completed
    FROM events
    WHERE event != 'app_launch' AND received_at >= datetime('now', '-90 days')
    GROUP BY app_version ORDER BY app_version DESC`],
];

const args = process.argv.slice(2);
const where = args.includes('--local') ? '--local' : '--remote';
const sqlAt = args.indexOf('--sql');
const command = sqlAt === -1
  ? QUERIES.map(([, sql]) => sql.trim()).join(';\n')
  : args[sqlAt + 1];
if (!command) {
  console.error('Usage: task telemetry:sql -- "SELECT * FROM events LIMIT 20"');
  process.exit(2);
}

let output;
try {
  output = execFileSync(
    'npx',
    ['--no-install', 'wrangler', 'd1', 'execute', 'DB', where, '--json', '--command', command],
    { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] },
  );
} catch (error) {
  // wrangler --json reports errors on stdout
  console.error(error.stdout || error.message);
  process.exit(1);
}

JSON.parse(output).forEach((result, i) => {
  if (sqlAt === -1) console.log(`\n${QUERIES[i][0]}`);
  else if (i > 0) console.log();
  const { results: rows, meta } = result;
  if (rows.length === 0 && meta?.changes) {
    console.log(`  ${meta.changes} ${meta.changes === 1 ? 'row' : 'rows'} changed`);
  } else {
    console.log(table(rows));
  }
});

/** Rows as an aligned text table; numbers right-aligned. */
function table(rows) {
  if (rows.length === 0) return '  (none)';
  const columns = Object.keys(rows[0]);
  const cells = rows.map((row) => columns.map((c) => String(row[c] ?? '')));
  const widths = columns.map((c, i) => Math.max(c.length, ...cells.map((r) => r[i].length)));
  const numeric = columns.map((c) => rows.every((row) => typeof row[c] === 'number'));
  const line = (values) => '  ' + values
    .map((v, i) => (numeric[i] ? v.padStart(widths[i]) : v.padEnd(widths[i])))
    .join('  ').trimEnd();
  return [line(columns), line(widths.map((w) => '-'.repeat(w))), ...cells.map(line)].join('\n');
}
