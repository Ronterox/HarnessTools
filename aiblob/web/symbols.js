function el(tag, text, className) {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  if (className) n.className = className;
  return n;
}

async function json(path) {
  const response = await fetch(path);
  if (!response.ok) throw Error(path + ' unavailable');
  return response.json();
}
const grid = document.querySelector('#cards');
try {
  const [project, snapshot] = await Promise.all([json('game-symbols.json'), json('edit-trial-data.json')]);
  const key = document.querySelector('#key');
  const mark = id => project.signs[id][0];
  for (const [glyph, meaning] of Object.values(project.signs)) key.append(el('dt',glyph),el('dd',meaning));

  grid.replaceChildren();
  for (const card of project.cards) {
    const [operation, subject] = card.parts;
    const glyph = [mark(operation), card.literal, mark(subject)].filter(Boolean).join(' ');
    key.append(el('dt', glyph), el('dd', card.title));
    const rule = el('details', null, subject === 'blocked' ? 'card tile' : 'card');
    const summary = el('summary'), signature = el('span', glyph, 'rule');
    signature.setAttribute('aria-hidden','true');
    summary.append(signature,el('span',card.title,'heading'));
    const body = el('div',null,'cases');
    for (const c of card.cases) {
      const row = el('div',null,'example');
      const label = c.label ?? (subject === 'blocked' ? c.input + (c.input === 1 ? ' tile on board' : ' tiles on board') : mark(operation) + c.argument + ' gold');
      const quantity = n => n === 0 ? '0' : mark(subject).repeat(n);
      const input = c.input == null ? mark('missing') : subject === 'blocked' ? String(c.input) : quantity(c.input);
      const result = el('span',input + ' ' + mark('result') + ' ' + quantity(c.output),'result');
      result.setAttribute('role','img');
      result.setAttribute('aria-label',(c.input == null ? 'No saved profile' : c.input) + ' yields ' + c.output + ' ' + project.signs[subject][1]);
      row.append(el('span',label),result);
      body.append(row);
    }
    const evidence = el('details',null,'evidence');
    evidence.append(el('summary','Recorded source'));
    for (const ref of card.source) {
      const f = snapshot.files.find(file => file.path === ref.file);
      if (!f || f.sha256 !== ref.hash) throw Error('Recorded source version does not match ' + ref.file);
      evidence.append(el('p',ref.file + ' · ' + ref.name + ' · L' + ref.start,'path'),
        el('pre',f.source.split('\n').slice(ref.start-1,ref.end).join('\n')));
    }
    body.append(evidence);
    rule.append(summary,body);
    grid.append(rule);
  }
} catch (error) {
  grid.textContent = 'Cannot display the recorded behavior. ' + error.message;
}
