import { execFileSync } from 'node:child_process';
import { copyFileSync } from 'node:fs';
import { resolve } from 'node:path';

const prefix = process.env.FINTHESIS_LAB_PREFIX ?? '../../forge/.venv';
execFileSync(process.execPath, [
  'node_modules/@jupyter/builder/lib/build-labextension.js',
  '--core-package-file', resolve(prefix, 'share/jupyter/lab/static/package.json'),
  process.cwd(),
], { stdio: 'inherit' });
const fonts = '../../docs/content/assets/branding/fonts/';
for (const font of ['geologica', 'red-hat-mono', 'stix-two-text']) {
  copyFileSync(fonts + 'LICENSE-' + font + '.txt',
    '../../forge/studio/labextension/' + font + '-LICENSE');
}
// marimo serves custom styles inline, so keep the Latin face addressable by name.
copyFileSync(fonts + 'red-hat-mono-latin-400-normal.woff2',
  '../../forge/studio/labextension/red-hat-mono.woff2');
