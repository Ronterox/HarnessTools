// This view reads one historical snapshot at a time. Body hashes resolve through the
// map's existing diff store, so reviewing an old step never reads today's checkout.
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function button(label, run, cls) {
  const node = el('button', label, cls);
  node.onclick = run;
  return node;
}
function sign(pattern) {
  const mark = el('span', pattern.mark, 'project-sign');
  mark.title = pattern.meaning;
  mark.setAttribute('role', 'img');
  mark.setAttribute('aria-label', pattern.meaning);
  return mark;
}
function section(title) {
  const node = el('section');
  node.append(el('h3', title));
  return node;
}
function disclosure(title, text) {
  const node = el('details');
  node.append(el('summary', title), el('p', text, 'statement'));
  return node;
}
function terms(text) {
  return (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
}
function displayField(field) {
  return field.slice(field.indexOf(':') + 1);
}

// Read the first CSV record, including escaped quotes and embedded newlines.
function csvHeader(text) {
  const cols = [];
  let value = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === '"') {
      if (quoted && text[i+1] === '"') { value += '"'; i++; }
      else quoted = !quoted;
    } else if (!quoted && (ch === '\n' || ch === '\r')) break;
    else if (!quoted && ch === ',') { cols.push(value); value = ''; }
    else value += ch;
  }
  return quoted ? [] : [...cols,value];
}

export function renderReview(root, ctx, target) {
  let at = ctx.at, generation = 0, timer;
  let fields, sourceIndex, historyIndex, currentView;
  const controls = el('div', null, 'controls');
  const step = el('select');
  step.ariaLabel = 'Review snapshot';
  ctx.steps.forEach((s, i) => {
    const op = el('option', `Step ${i + 1} · ${s.file || s.tool || 'edit'}`);
    op.value = i;
    step.append(op);
  });
  step.value = at;
  const query = el('input');
  query.id = 'reviewQuery';
  query.type = 'search';
  query.placeholder = 'Find a file, symbol, value or source phrase';
  query.ariaLabel = 'Search this snapshot';
  const view = el('div');
  controls.append(step, button('Turn', () => { query.value = ''; overview(); }), button('File history', () => { query.value = ''; history(); }), query);
  const key = el('details');
  key.id = 'reviewKey';
  const vocabulary = el('div', null, 'project-legend');
  key.append(el('summary', 'Project symbol key'), vocabulary);
  key.ontoggle = () => { if (key.open) ctx.renderProjectLegend(vocabulary); };
  root.replaceChildren(controls, key, view);

  function reset() {
    fields = new Map();
    sourceIndex = null;
    historyIndex = null;
    for (const f of ctx.index[at].funcs.values()) {
      for (const name of new Set([...f.data, ...(f.resources || []).map(r => r.field)])) {
        if (!fields.has(name)) fields.set(name, []);
        fields.get(name).push(f);
      }
    }
  }
  function replace(...nodes) {
    ++generation;
    clearTimeout(timer);
    view.replaceChildren(...nodes);
    return generation;
  }
  function mark(view, key = '') {
    currentView = view;
    Object.assign(root.dataset, { view, key, step:String(at + 1) });
  }
  function overview() {
    mark('turn');
    const s = ctx.steps[at];
    const title = el('h3', s.author === 'worktree' ? s.tool : s.author === 'git' ? 'Commit' : `Turn ${s.turn}`);
    const selected = [];
    for (let i = 0; i <= at; ++i) {
      const other = ctx.steps[i];
      if (s.author === 'git' ? i === at : other.author !== 'git' && other.turn === s.turn
            && other.session === s.session && other.agent === s.agent) selected.push(i);
    }
    const changes = new Map();
    for (const i of selected) {
      for (const b of ctx.steps[i].blobs) {
        if (b.delta.state === 'same') continue;
        changes.set(b.id, { b, i, weight: (changes.get(b.id)?.weight || 0) + b.delta.added + b.delta.removed });
      }
      if (i) for (const [id, b] of ctx.index[i - 1].blobs) {
        if (!ctx.index[i].blobs.has(id)) changes.set(id, { b, i: i - 1, weight: b.size, gone: true });
      }
    }
    const request = s.author !== 'git' && (!s.agent || s.agent === 'main') && ctx.prompts[s.turn];
    const blocks = [title];
    if (request) blocks.push(disclosure('Human request · ' + request.split('\n')[0], request));
    else if (s.author !== 'git' && s.author !== 'worktree') blocks.push(el('small', 'Human request unavailable in this recording.'));
    const statements = selected.filter((i, n) => ctx.steps[i].said && ctx.steps[i].said !== ctx.steps[selected[n-1]]?.said);
    if (statements.length) blocks.push(disclosure(s.author === 'git' ? 'Commit subject' : s.author === 'worktree' ? 'Snapshot details' : 'Recorded agent statements',
      statements.map(i => `Step ${i + 1} · ${ctx.steps[i].said}`).join('\n\n')));
    const annotated = [...fields].filter(([field, funcs]) => funcs.some(f => f.resources?.some(r => r.field === field)));
    if (annotated.length) {
      const panel = section('Context fields'), chips = el('div', null, 'wrap');
      for (const [field, funcs] of annotated) {
        const chip = button(displayField(field), () => resource(field));
        const outcomes = new Map();
        for (const f of funcs) for (const fact of f.resources || []) {
          if (fact.field !== field) continue;
          const pattern = ctx.connectionPattern(fact);
          if (pattern) outcomes.set(pattern.mark, pattern);
        }
        if (outcomes.size === 1) chip.prepend(sign(outcomes.values().next().value), ' ');
        chips.append(chip);
      }
      panel.append(chips); blocks.push(panel);
    }
    const changePanel = section('Changed in this turn');
    changePanel.append(el('small', `${selected.length} recorded edit${selected.length === 1 ? '' : 's'} through step ${at + 1} · select a change to open its map`));
    const areas = new Map();
    for (const item of [...changes.values()].sort((a,b) => b.weight-a.weight)) {
      const { b, i } = item;
      const area = ctx.steps[i].areaMap.get(b.area)?.caption || b.area || 'Other changes';
      if (!areas.has(area)) areas.set(area, []);
      areas.get(area).push(item);
    }
    const grid = el('div',null,'areas');
    for (const [name, items] of areas) {
      const tile = el('div',null,'area');
      const header = el('div',null,'row');
      header.append(el('strong',name),el('small',String(items.length)));
      tile.append(header);
      const more = el('details');
      more.append(el('summary',String(items.length-2) + ' more'));
      items.forEach(({b,i,gone}, n) => {
        const row = button('', () => b.path ? history(b.path, i, b.id) : ctx.locate(i,b.id));
        const caption = el('span');
        caption.append(sign(ctx.changePattern(b, gone)), ' ', (b.face || '')+' '+(b.title || b.id));
        row.append(caption,
          el('small',b.path ? `File history at step ${at+1}` : `${gone ? 'removed · last seen' : b.kind} · step ${i+1}`));
        (n < 2 ? tile : more).append(row);
      });
      if (items.length > 2) tile.append(more);
      grid.append(tile);
    }
    if (!areas.size) grid.append(el('small', 'No changed blobs recorded.'));
    changePanel.append(grid); replace(...blocks, changePanel);
  }

  function resource(field) {
    mark('resource',field);
    const funcs = fields.get(field);
    if (!funcs) { replace(el('p', 'Field unavailable at this step.')); return; }
    const facts = funcs.flatMap(f => (f.resources || []).filter(r => r.field === field).map(r => ({ f, r })));
    const left = el('div', null, 'stack'), right = el('div', null, 'stack');
    const center = el('div', null, 'resource');
    center.append(el('strong', displayField(field)));
    if (facts.length && field.startsWith('ctx:g.')) center.append(el('small', 'g · Flask app-context proxy'));
    if (facts.length && field.startsWith('ctx:session.')) center.append(el('small', 'session · Flask session proxy'));
    const flow = el('div', null, 'flow');
    for (const { f, r } of facts) {
      const writing = r.role === 'write';
      const node = button('', () => symbol(f.qual, r.guardLine || r.line),
        writing ? ({ 'when absent':'guarded', 'direct assignment':'direct' }[r.mode] || 'unknown') : '');
      const pattern = ctx.fieldPattern(r);
      if (pattern) node.append(sign(pattern), ' ');
      node.append(el('strong', f.qual), el('small', writing ? 'Write · ' + r.mode : r.role === 'clear' ? 'Remove field' : 'Read field'));
      if (r.guard) node.append(el('code', r.guard));
      (writing ? left : right).append(node);
    }
    if (!left.childElementCount) left.append(el('small', 'No classified writer'));
    if (!right.childElementCount) right.append(el('small', 'No classified read or clear'));
    flow.append(left, el('span','→','arrow'), center, el('span','→','arrow'), right);
    const blocks = [el('h3', displayField(field)), el('small', `Step ${at + 1} · recorded field operations`)];
    if (facts.length) blocks.push(flow);
    const cleanups = facts.filter(({r}) => r.closeLine && r.registrations?.length);
    for (const { f, r } of facts) {
      if (!r.secondCall) continue;
      const example = section('Two calls to ' + f.name);
      const signature = ctx.connectionPattern(r);
      if (signature) example.append(sign(signature));
      example.append(el('small', 'Same Flask app context · field starts empty · both calls succeed'));
      const sequence = el('div', null, 'sequence');
      const current = r.secondCall === 'reuse' ? 'A' : 'B';
      sequence.append(button('① Open A', () => symbol(f.qual, r.line)), el('span', '→'),
        button(current === 'A' ? '② Return A again' : '② Open B', () => symbol(f.qual, r.guardLine || r.line)));
      for (const cleanup of cleanups) {
        sequence.append(el('span','→'), button('Context exit · close ' + current, () => symbol(cleanup.f.qual,cleanup.r.closeLine)));
      }
      example.append(sequence); blocks.push(example);
    }
    const types = new Set();
    for (const { r } of facts) {
      if (!r.value || types.has(r.value.qual)) continue;
      types.add(r.value.qual);
      blocks.push(button(`Value from ${r.value.qual} → ${r.value.type}`, () => symbol(r.value.qual, r.value.line)));
    }
    const hooks = new Set();
    for (const { f, r } of facts) for (const hook of r.registrations || []) {
      if (hooks.has(hook.source)) continue;
      hooks.add(hook.source);
      blocks.push(button('App-context teardown → ' + f.qual + ' · ' + hook.source, () => symbol(hook.qual, hook.line)));
    }
    if (facts.length && field.startsWith('ctx:g.')) {
      blocks.push(disclosure('What is g here?', 'Flask supplies g as a Werkzeug LocalProxy. By default it points to a flask.ctx._AppCtxGlobals object for the active application context. Code in the same context sees the same fields. A new context starts with its own object.'));
    }
    const refs = funcs.filter(f => !facts.some(row => row.f === f));
    if (refs.length) {
      const related = section('Other references'), list = el('div', null, 'wrap');
      for (const f of refs) list.append(button(f.qual, () => symbol(f.qual)));
      related.append(list); blocks.push(related);
    }
    replace(...blocks);
  }

  async function symbol(qual, focus, match = '') {
    mark('symbol',qual);
    const f = ctx.index[at].funcs.get(qual);
    if (!f) { replace(el('p', 'Function unavailable at this step.')); return; }
    const header = el('div', null, 'row');
    header.append(el('h3', qual), button('Locate on map', () => ctx.locate(at, ctx.index[at].owner.get(qual), qual)));
    const chips = el('div', null, 'wrap');
    for (const field of f.data) chips.append(button(displayField(field), () => resource(field)));
    const source = section('Recorded source');
    const location = el('small', `${f.file} · lines ${f.start}–${f.end} · step ${at + 1}`);
    const id = replace(header, location, chips, source);
    let text;
    try { text = (await ctx.texts([f.hash])).get(f.hash); } catch { /* fall back to the retained preview */ }
    if (id !== generation) return;
    if (text == null) {
      const site = (f.resources || []).find(r => focus != null && (r.line === focus || r.guardLine === focus));
      if (site) source.append(el('small','Recorded operation'), el('pre',[site.guard,site.source].filter(Boolean).join('\n')));
      source.append(el('small','Full body unavailable. Recorded preview follows.'), el('pre', f.snippet.join('\n')));
      return;
    }
    const lines = text.split('\n');
    // Carved command branches and module-level bodies may have discontinuous source positions.
    const contiguous = lines.length === f.end - f.start + 1 && f.name !== '<module>';
    const start = focus && contiguous ? focus - f.start : match ? lines.indexOf(match) : -1;
    if (start >= 0 && start < lines.length) {
      const lo = Math.max(0, start-1), hi = Math.min(lines.length, start+3);
      source.append(el('small', contiguous ? `${f.file} · lines ${f.start+lo}–${f.start+hi-1}` : 'Matching passage'),
        el('pre', lines.slice(lo,hi).join('\n')));
      const full = el('details');
      full.append(el('summary','Full recorded function'), el('pre',text));
      source.append(full);
    } else source.append(el('pre',text));
  }

  function fileIndex() {
    return historyIndex ||= ctx.fileHistory(at).then(data => {
      const paths = new Map();
      if (data) for (let i = 0; i <= at; i++) {
        for (const [p,h] of Object.entries(data.records[i]?.f || {})) {
          if (h != null) paths.set(p,i);
        }
      }
      for (const b of ctx.index[at].blobs.values()) if (b.path) paths.set(b.path,at);
      return {data,paths};
    });
  }

  async function history(path, mapStep, mapId) {
    mark('history',path || '');
    const id = replace(el('small','Reading recorded file versions…'));
    const {data,paths:knownPaths} = await fileIndex();
    if (id !== generation) return;
    const mapLink = mapId ? button('Open file on map at step ' + (mapStep+1), () => ctx.locate(mapStep,mapId)) : null;
    if (!data) { replace(el('p','File history unavailable in this recording.'), ...(mapLink ? [mapLink] : [])); return; }
    const { before, entries, after, records } = data;
    const paths = [...new Set([...Object.keys(entries), ...before.keys(), ...after.keys(), ...knownPaths.keys(), ...(path ? [path] : [])])];
    const panel = section('Historical file map');
    panel.append(el('small','The diff reader compares two dictionaries of tracked paths and their stored version IDs.'));
    if (paths.length) {
      const select = el('select');
      select.ariaLabel = 'Tracked path';
      for (const p of paths) { const op = el('option',p); op.value = p; select.append(op); }
      path ||= paths[0];
      select.value = path;
      select.onchange = () => history(select.value);
      root.dataset.key = path;
      const listed = Object.hasOwn(entries,path);
      const action = listed ? entries[path] === null ? 'null → remove path' : 'record version' : 'path omitted';
      const chain = el('div',null,'history');
      for (const [label,value] of [['Before',before.get(path) ?? 'absent'],['Stored edit',action],['After',after.get(path) ?? 'absent']]) {
        const cell = el('div');
        cell.append(el('small',label),el('strong',value)); chain.append(cell);
      }
      panel.append(select,chain);
      if (!listed && before.has(path)) panel.append(el('p','The reader carries the earlier version forward.'));
      if (!listed && !before.has(path)) panel.append(el('p','This path has no stored version at either step.'));
      if (listed && entries[path] === null) panel.append(el('p','The reader drops this path from the snapshot used for comparison.'));
      const changes = section('Recorded modifications');
      const versions = el('select');
      versions.ariaLabel = 'Recorded modification';
      const edits = [];
      let previous;
      for (let i = 0; i <= at; i++) {
        const edit = records[i]?.f;
        if (!edit || !Object.hasOwn(edit,path)) continue;
        const hash = edit[path];
        const action = hash == null ? 'Removed' : previous == null ? 'Added' : 'Updated';
        const option = el('option',`Step ${i+1} · ${action} · ${hash ?? previous ?? ''}`);
        option.value = edits.length;
        versions.append(option); edits.push({hash,previous,i}); previous = hash;
      }
      if (edits.length) {
        changes.append(versions);
        versions.value = String(edits.length-1);
        const preview = el('div');
        changes.append(preview); panel.append(changes);
        let epoch = 0;
        async function version() {
          const request = ++epoch;
          const {hash,previous,i} = edits[Number(versions.value)];
          const h = hash ?? previous;
          preview.replaceChildren(el('small',hash == null ? 'Last version before removal' : 'Stored contents'));
          if (!h || h.startsWith('bin:')) return;
          let text;
          try { text = (await ctx.texts([h])).get(h); } catch { /* missing body */ }
          if (request !== epoch) return;
          if (text == null) { preview.append(el('small','Stored text unavailable.')); return; }
          if (path.toLowerCase().endsWith('.csv')) {
            const header = el('div',null,'wrap');
            const scope = el('select');
            scope.ariaLabel = 'Snapshot for column search';
            for (const j of new Set([at, hash == null ? i-1 : i])) {
              if (j < 0) continue;
              const op = el('option',`Search source at step ${j+1}`); op.value=j; scope.append(op);
            }
            for (const field of csvHeader(text).filter(Boolean))
              header.append(button(field,() => {
                if (at !== Number(scope.value)) { at=Number(scope.value); step.value=at; reset(); }
                query.value=field; search(true);
              }));
            preview.append(el('small','CSV columns · select a field to find its uses'),scope,header);
          }
          const excerpt = el('details');
          excerpt.append(el('summary',hash == null ? `Preview text before removal at step ${i+1}` : `Preview recorded text · step ${i+1}`),el('pre',text.slice(0,3200)));
          preview.append(excerpt);
        }
        versions.onchange = version;
        version();
      }
      if (String(before.get(path)).startsWith('bin:') || String(after.get(path)).startsWith('bin:'))
        panel.append(el('p','This recording stores binary length. Equal markers alone cannot establish byte equality.'));
    } else panel.append(el('p','No file versions recorded through this step.'));
    if (ctx.index[at].funcs.has('diffs.Reader.fmap'))
      panel.append(button('Inspect diffs.Reader.fmap', () => symbol('diffs.Reader.fmap')));
    if (mapLink) panel.append(mapLink);
    replace(panel);
  }

  async function buildIndex(snapshot) {
    const funcs = [...ctx.index[snapshot].funcs.values()];
    const docs = [];
    for (let k = 0; k < funcs.length; k += 128) {
      const batch = funcs.slice(k,k + 128);
      let texts;
      try { texts = await ctx.texts(batch.map(f => f.hash)); } catch { texts = new Map(); }
      for (const f of batch) {
        const lines = (texts.get(f.hash) ?? f.snippet.join('\n')).split('\n');
        docs.push({ f, lines, words: new Set(terms(lines.join(' '))) });
      }
    }
    return docs;
  }
  async function search(includeBodies = false) {
    const cue = query.value.trim().toLowerCase();
    if (!cue) { overview(); return; }
    mark('search', cue);
    const exact = [];
    for (const f of ctx.index[at].funcs.values()) {
      if (f.qual.toLowerCase() === cue || f.qual.toLowerCase().endsWith('.'+cue)) {
        const row = button('', () => symbol(f.qual));
        row.append(el('strong',f.qual),el('small',f.file));
        exact.push(row);
      }
    }
    for (const field of fields.keys()) {
      if (field.toLowerCase() === cue || displayField(field).toLowerCase() === cue)
        exact.unshift(button(displayField(field), () => resource(field)));
    }
    const paths = new Map();
    const cueTerms = terms(cue);
    const pending = generation;
    const {paths:knownPaths} = await fileIndex();
    if (pending !== generation) return;
    for (const [path,i] of knownPaths) {
      const name = path.toLowerCase(), parts = terms(name);
      const related = cueTerms.length > 1 && cueTerms.every(t =>
        parts.some(p => t === p || (t.length >= 4 && p.length >= 4 && t.slice(0,4) === p.slice(0,4))));
      if (!name.includes(cue) && !related) continue;
      const owner=ctx.index[i].blobs.get('file:'+path);
      paths.set(path, {score:120,label:path,reason:'File history · step '+(at+1),
        action:() => history(path,i,owner?.id)});
    }
    if ((exact.length || paths.size) && !includeBodies) {
      const list = el('div', null, 'rows');
      list.append(...exact);
      const matches = [...paths.values()].sort((a,b) => a.label.length-b.label.length || a.label.localeCompare(b.label));
      function showPaths(from) {
        for (const hit of matches.slice(from,from+12)) {
          const row = button('',hit.action);
          row.append(el('strong',hit.label),el('small',hit.reason));
          list.append(row);
        }
        if (matches.length > from+12) {
          const next = button('More matching files', () => { next.remove(); showPaths(from+12); });
          list.append(next);
        }
      }
      showPaths(0);
      replace(el('small',`Matching names · step ${at+1}`),list,button('Also search recorded source',() => search(true)));
      return;
    }
    const id = replace(el('small','Searching this snapshot…'));
    const words = [...new Set(terms(cue))];
    const docs = await (sourceIndex ||= buildIndex(at));
    if (id !== generation) return;
    const results = [...paths.values()];
    for (const field of fields.keys()) {
      if (field.toLowerCase().includes(cue)) results.push({ score: 100, label: displayField(field), reason:'Data symbol', action: () => resource(field) });
    }
    for (const { f, lines, words: bodyWords } of docs) {
      const name = f.qual.toLowerCase();
      const inName = name.includes(cue);
      if (!inName && (!words.length || !words.every(w => bodyWords.has(w)))) continue;
      const line = lines.find(s => s.toLowerCase().includes(cue)) || lines.find(s => terms(s).some(w => words.includes(w))) || '';
      const score = name === cue || name.endsWith('.'+cue) ? 200 : inName ? 90 : line.toLowerCase().includes(cue) ? 45 : 10;
      results.push({score, label:f.qual, reason:line.trim() || f.file, action:() => symbol(f.qual, null, line)});
    }
    results.sort((a,b) => b.score-a.score || a.label.localeCompare(b.label));
    const list = el('div',null,'rows');
    function more(from) {
      for (const hit of results.slice(from,from+24)) {
        const row = button('',hit.action);
        row.append(el('strong',hit.label),el('small',hit.reason));
        list.append(row);
      }
      if (results.length > from+24) {
        const next = button('More matches',() => { next.remove(); more(from+24); });
        list.append(next);
      }
    }
    more(0);
    replace(el('small',`${results.length} matches · step ${at+1}`),list);
  }
  step.onchange = () => {
    at = Number(step.value); reset();
    const key = root.dataset.key;
    if (currentView === 'history') history(key);
    else if (currentView === 'resource') resource(key);
    else if (currentView === 'symbol') symbol(key);
    else if (query.value) search();
    else overview();
  };
  query.oninput = () => { ++generation; clearTimeout(timer); timer = setTimeout(search,120); };
  query.onkeydown = e => { if (e.key === 'Enter') { clearTimeout(timer); search(); } };
  reset();
  if (target.search) { query.value = target.search; search(); }
  else if (target.fileHistory) history(target.path);
  else if (target.resource) resource(target.resource);
  else if (target.symbol) symbol(target.symbol);
  else overview();
}
