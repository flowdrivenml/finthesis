import { execFileSync } from 'node:child_process';
import { copyFileSync } from 'node:fs';
import { resolve } from 'node:path';

const prefix = process.env.FINTHESIS_LAB_PREFIX ?? '../../forge/.venv';
execFileSync(process.execPath, [
  'node_modules/@jupyter/builder/lib/build-labextension.js',
  '--core-package-file', resolve(prefix, 'share/jupyter/lab/static/package.json'),
  process.cwd(),
], { stdio: 'inherit' });
for (const font of ['jetbrains-mono', 'source-sans-3', 'source-serif-4']) {
  copyFileSync('node_modules/@fontsource-variable/' + font + '/LICENSE',
    '../../forge/studio/labextension/' + font + '-LICENSE');
}
// marimo serves custom styles inline, so keep the Latin face addressable by name.
copyFileSync('node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2',
  '../../forge/studio/labextension/jetbrains-mono.woff2');
