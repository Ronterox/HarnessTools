import fs from 'node:fs';
import path from 'node:path';
import { summarize } from './analyze.mjs';
import { render } from './render.mjs';

const [input, output, ...rest] = process.argv.slice(2);
if (!input || !output || rest.length || !/\.html?$/i.test(output)) {
  console.error('Usage: node cli.mjs input.js output.html');
  process.exitCode = 2;
} else {
  try {
    const scopes = summarize(input);
    fs.writeFileSync(output, render(path.basename(input), scopes));
    console.log(output + ' · ' + scopes.length + ' scopes');
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
