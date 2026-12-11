// Generate the first project's visual vocabulary from the frozen study snapshot.
// Execute only the two known, local modules used by this curated example.
import { createHash } from 'node:crypto';
import { mkdtemp, readFile, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const web = new URL('../web/', import.meta.url);
const snapshot = JSON.parse(await readFile(new URL('edit-trial-data.json', web), 'utf8'));
const folder = await mkdtemp(join(tmpdir(), 'aiblob-game-'));
try {
  const files = snapshot.files.filter(f => ['game/progress.ts', 'game/config.ts'].includes(f.path));
  for (const f of files) {
    if (createHash('sha256').update(f.source).digest('hex') !== f.sha256) throw Error('Snapshot mismatch: ' + f.path);
    await writeFile(join(folder, f.path.split('/').pop()), f.source);
  }
  const {loadProgress, addGold, spendGold} = await import(pathToFileURL(join(folder, 'progress.ts')).href);
  const {blockedCountForSize} = await import(pathToFileURL(join(folder, 'config.ts')).href);
  const load = (gold?: number) => loadProgress({getItem: () => gold === undefined ? null : JSON.stringify({gold})});
  const source = (...names: string[]) => names.map(name => {
    const file = files.find(f => f.functions.some(fn => fn.name === name));
    if (!file) throw Error('Missing source: ' + name);
    const fn = file.functions.find(fn => fn.name === name);
    return {file: file.path, hash: file.sha256, name, start: fn.start, end: fn.end};
  });
  const signs = {
    initial: ['[1]', 'initial value'], gain: ['+', 'add'], spend: ['−', 'subtract'], floor: ['≥', 'lower bound'],
    missing: ['∅', 'no saved profile'], result: ['→','observed result'], gold: ['🪙', 'gold'], blocked: ['⬛', 'blocked tile'],
  };
  const change = (operation, before, amount) => ({
    input: before, argument: amount, output: operation(load(before), amount).gold,
  });
  // The bound is a literal in the parsed call. Rendering it as a floor would be
  // misleading for Math.max(a, b) with two changing inputs.
  const config = files.find(f => f.path === 'game/config.ts');
  const blocked = config.functions.find(fn => fn.name === 'blockedCountForSize');
  const maximum = blocked.flow.find(row => row.kind === 'call' && row.parts[0].text === 'Math.max');
  const lowerBound = maximum?.parts[1].text;
  if (!/^\d+$/.test(lowerBound ?? '')) throw Error('No constant lower bound in blockedCountForSize');
  const cards = [
    {parts:['initial','gold'], title:'Starting gold', source:source('loadProgress','emptyData'),
     cases:[{label:'First launch', input:null, output:load().gold},
            {label:'Saved player', input:2, output:load(2).gold}]},
    {parts:['gain','gold'], title:'Gain gold', source:source('addGold'),
     cases:[change(addGold,2,1), change(addGold,2,2.7)]},
    {parts:['spend','gold'], title:'Spend gold', source:source('spendGold'),
     cases:[change(spendGold,2,1), change(spendGold,2,5)]},
    {parts:['floor','blocked'], literal:lowerBound, title:'Minimum blocked tiles', source:source('blockedCountForSize'),
     cases:[1,4,10].map(size => ({input:size, output:blockedCountForSize(size)}))},
  ];
  await writeFile(new URL('game-symbols.json', web), JSON.stringify({project:'ImageBreaker', signs, cards}, null, 2)+'\n');
} finally {
  await rm(folder, {recursive:true, force:true});
}
