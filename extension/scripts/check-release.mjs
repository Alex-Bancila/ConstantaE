// Checks the release builds before they are published (.github/workflows/release.yml):
// each manifest has the tag's version and may call the production backend.
//
//   node scripts/check-release.mjs 1.2.3 https://api.example.ro
import { existsSync, readdirSync, readFileSync } from 'node:fs';

const [version, apiUrl] = process.argv.slice(2);
if (!version || !apiUrl) {
  console.error('usage: node scripts/check-release.mjs <version> <api url>');
  process.exit(2);
}

const api = new URL(apiUrl);
const hostPermission = `${api.protocol}//${api.hostname}/*`;
const builds = [
  // MV3 keeps host access in host_permissions, MV2 (Firefox) in permissions.
  { dir: '.output/chrome-mv3', key: 'host_permissions' },
  { dir: '.output/firefox-mv2', key: 'permissions' },
];
const problems = [];

for (const { dir, key } of builds) {
  const file = `${dir}/manifest.json`;
  if (!existsSync(file)) {
    problems.push(`${file} is missing`);
    continue;
  }
  const manifest = JSON.parse(readFileSync(file, 'utf8'));
  if (manifest.version !== version) problems.push(`${file}: version ${manifest.version}, expected ${version}`);
  const granted = manifest[key] ?? [];
  if (!granted.includes(hostPermission)) problems.push(`${file}: ${key} lacks ${hostPermission} (has ${granted.join(', ')})`);
  if (granted.some((permission) => /localhost|127\.0\.0\.1/.test(permission))) {
    problems.push(`${file}: ${key} still allows localhost`);
  }
  console.log(`${file}: version ${manifest.version}, ${key}: ${granted.join(', ')}`);
}

const zips = readdirSync('.output').filter((name) => name.endsWith('.zip'));
for (const target of ['chrome', 'firefox']) {
  if (!zips.some((name) => name.endsWith(`-${version}-${target}.zip`))) problems.push(`no ${target} zip for ${version}`);
}
console.log(`zips: ${zips.join(', ')}`);

if (problems.length) {
  for (const problem of problems) console.error(`::error::${problem}`);
  process.exit(1);
}
