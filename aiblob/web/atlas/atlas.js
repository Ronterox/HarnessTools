'use strict';
const view = document.querySelector('#view');
const esc = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const rev = fixture.revision.slice(0, 7);
const pre = (value) =>
  `<pre>${esc(typeof value === 'string' ? value : JSON.stringify(value, null, 2))}</pre>`;
const link = (id, content, cls = '') => `<a href="#${id}" class="${cls}">${content}</a>`;
function snippet(file, first, last) {
  return fixture.sources[file]
    .split('\n')
    .slice(first - 1, last)
    .map((s, i) => `${String(first + i).padStart(3)}  ${s}`)
    .join('\n');
}
function source(file, first, last, label = 'Source') {
  return `<details class="source"><summary>${esc(label)} · ${file} L${first}–${last}</summary><small>Fixture ${rev}</small>${pre(snippet(file, first, last))}</details>`;
}
function receipt(key) {
  return `<details><summary>Observed run · ${key}</summary><small>Isolated server and data file at ${rev}</small>${pre(fixture.runs[key])}</details>`;
}
function heading(kicker, title, sub = '') {
  return `<div class="eyebrow">${kicker}</div><h1>${title}</h1>${sub ? `<p class="sub">${sub}</p>` : ''}`;
}
const pictures = {
  create: '<span class="glyph">＋</span><span class="slip">□ ━━━</span>',
  toggle: '<span class="slip">□ ━━</span> → <span class="slip">☑ <s>━━</s></span>',
  filter: '<span class="slip">☑ ━━<br>□ ━━</span> → <span class="slip">□ ━━</span>',
  clear: '<span class="slip">☑ <s>━━</s></span><span class="glyph">−</span>',
  undo: '<span class="glyph">↶</span><span class="slip">☑ ━━<br>□ ━━</span>',
};
function tile(id) {
  const s = stories[id];
  return link(
    id,
    `<div aria-hidden="true" class="thumb ${s.theme}">${pictures[id]}</div><strong>${s.name} ↗</strong>`,
    'tile',
  );
}
function searchResults(value) {
  const terms = value.toLowerCase().match(/[a-z0-9]+/g) || [];
  const ranked = Object.entries(stories)
    .map(([id, s]) => {
      const words = (s.name + ' ' + s.cue + ' ' + s.words).toLowerCase().match(/[a-z0-9]+/g);
      return [
        id,
        terms.filter((term) => words.some((w) => w === term || (term.length >= 4 && w.startsWith(term))))
          .length,
      ];
    })
    .filter(([, score]) => !terms.length || score)
    .sort((a, b) => b[1] - a[1]);
  return (
    ranked.map(([id]) => tile(id)).join('') ||
    '<p class="empty">No matching behavior. Try a control, action or output.</p>'
  );
}
function project() {
  view.innerHTML =
    heading('Project explorer', 'test-webapp', 'What can someone do here?') +
    `<div class="grid"><div class="hero"><div class="cap">Browser · select a control to trace</div><div class="window"><div class="bar">localhost /</div><div class="app"><h3>Todos</h3><div class="row">${link('create', 'What needs doing?', 'fake-input')}${link('create', 'Add', 'btn')}</div><div class="filters">${['All', 'Active', 'Done'].map((x) => link('filter/' + x.toLowerCase(), x)).join('')}</div><div class="row">${link('toggle/reopen', '☑ &nbsp; Pack camera', 'task done')}</div><div class="row">${link('toggle/finish', '□ &nbsp; Charge batteries', 'task')}</div>${link('clear', 'Clear completed (1)', 'btn')}</div></div></div><div class="intro"><div class="eyebrow">Headless client · same project</div><h2>What the API returns</h2><p>A client can read the same list the page renders. Pick a response or a saved record to see who produced it.</p><div class="actions">${link('toggle/response', '200 · done = true ↗', 'btn')}${link('create/file', 'todos.json · nextId ↗', 'btn')}</div></div></div><div class="row between"><h2>Explore a behavior</h2><input type="search" class="search" id="search" aria-label="Find a behavior" placeholder="Find by action, control or output"></div><div class="tiles" id="tiles">${searchResults('')}</div>`;
  view
    .querySelector('#tiles')
    .insertAdjacentHTML(
      'afterend',
      '<label class="note"><input type="checkbox" id="blind">Try the thumbnails with titles hidden</label>',
    );
  const tiles = view.querySelector('#tiles');
  document.querySelector('#blind').onchange = (e) => {
    tiles.classList.toggle('blind', e.target.checked);
    tiles.querySelectorAll('.revealed').forEach((tile) => tile.classList.remove('revealed'));
  };
  tiles.onclick = (e) => {
    const tile = e.target.closest('.tile');
    if (tile && tiles.classList.contains('blind') && !tile.classList.contains('revealed')) {
      e.preventDefault();
      tile.classList.add('revealed');
      tile.querySelector('strong').textContent = stories[tile.hash.slice(1)].name + ' · Open →';
    }
  };
  view.insertAdjacentHTML(
    'beforeend',
    '<details class="guide"><summary>More experiments from aiblob</summary><ul><li><a href="../fieldguide/index.html#project/legacy">Follow a legacy record into today’s parser</a></li><li><a href="../symbols.html">Read the game’s visual vocabulary</a></li><li><a href="../index.html?src=connection-pair.json&review=1">Follow a value through two versions of a map</a></li><li><a href="../edit-trial.html">Compare finding an edit with an editor</a></li><li><a href="../study.html">Try discovery on a larger project map</a></li></ul></details>',
  );
  document.querySelector('#search').oninput = (e) => {
    document.querySelector('#tiles').innerHTML = searchResults(e.target.value);
  };
}
function compareRuns(id) {
  const options =
    id === 'create'
      ? [
          ['create', 'Padded title'],
          ['blank', 'Blank title'],
          ['failed', 'Write fails'],
        ]
      : [
          ['undo', 'Second client adds'],
          ['empty', 'Undo again'],
          ['restart', 'Server restarts'],
        ];
  const panel = document.createElement('section');
  panel.className = 'scenario';
  panel.innerHTML =
    '<h2>Compare outcomes</h2><div class="row"></div><div class="readout" aria-live="polite"></div>';
  const controls = panel.querySelector('.row'),
    readout = panel.querySelector('.readout');
  function select(key) {
    const run = fixture.runs[key];
    for (const button of controls.children)
      button.setAttribute('aria-pressed', String(button.value === key));
    const rows = (items) =>
      items
        .map(
          (t) =>
            '<div class="record">' +
            (t.done ? '☑' : '□') +
            ' ' +
            esc(t.title) +
            ' <small>#' +
            t.id +
            '</small></div>',
        )
        .join('') || 'Empty list';
    const context = {
      create: 'From an empty list, submit “  Pack camera  ”.',
      blank: 'With Pack camera already saved, submit three spaces.',
      failed:
        'Charge batteries and Bring tripod are saved. Submit Check light while the temporary file cannot be written.',
      undo: 'After clearing Pack camera, another client adds Bring tripod. Send one undo.',
      empty: 'All three tasks have been restored. Send the same undo request a second time.',
      restart: 'Clear Pack camera again. Restart the server before sending undo.',
    };
    readout.innerHTML =
      '<p class="scenario-context">' +
      context[key] +
      '</p><div class="metrics"><div class="metric"><div class="cap">API response</div><strong>' +
      run.response.status +
      '</strong><code>' +
      esc(run.response.method + ' ' + run.response.route) +
      '</code></div><div class="metric"><div class="cap">Next client reads</div>' +
      rows(run.list.body) +
      '</div><div class="metric"><div class="cap">File on disk</div>' +
      rows(run.file.todos) +
      '</div></div>' +
      receipt(key);
  }
  for (const [key, label] of options) {
    const button = document.createElement('button');
    button.value = key;
    button.textContent = label;
    button.onclick = () => select(key);
    controls.append(button);
  }
  select(options[0][0]);
  return panel;
}
function story(id, entry) {
  const s = stories[id];
  view.innerHTML =
    link('project', '← Project', 'crumb') +
    heading('Behavior trace', s.name, s.prompt) +
    `<div class="flow">${s.path.map(([name, value, desc, file, start, end]) => `<article><div class="cap">${name}</div><h3>${esc(value)}</h3><p>${desc}</p>${source(file, start, end)}</article>`).join('')}</div><div class="callout"><strong>Result</strong>${s.result}</div>` +
    `<details><summary>What does <code>${s.term[0]}</code> mean here?</summary><p>${s.term[1]}</p></details>` +
    (s.run && !['create', 'undo'].includes(id) ? receipt(s.run) : '') +
    source(tests, ...s.check, 'Behavior check') +
    (s.extra ? source(...s.extra, 'Event registration') : '') +
    (s.scope
      ? `<p class="actions"><a href="../server-branches.html#${s.scope}">Open generated branch summary ↗</a></p>`
      : '');
  if (id === 'toggle' && ['reopen', 'finish'].includes(entry)) {
    const reopen = entry === 'reopen';
    view.querySelector('h1').textContent = reopen ? 'Reopen a task' : 'Mark complete';
    view.querySelector('h1 + p').textContent = reopen
      ? 'Pack camera is complete. What changes when the user clicks its title?'
      : 'Charge batteries is active. What changes when the user clicks its title?';
    const stage = view.querySelectorAll('.flow article h3');
    stage[0].textContent = reopen ? 'Pack camera · #1' : 'Charge batteries · #2';
    stage[1].textContent = reopen ? 'true → false' : 'false → true';
    stage[2].textContent = 'done = ' + !reopen;
    view.querySelector('.callout').innerHTML =
      '<strong>Predicted from the route</strong>The same task keeps its ID. Its saved flag becomes ' +
      !reopen +
      '.';
  }
  if (id === 'filter' && ['all', 'active', 'done'].includes(entry)) {
    const rows = {
      all: 'Pack camera and Charge batteries',
      active: 'Charge batteries',
      done: 'Pack camera',
    };
    const stage = view.querySelectorAll('.flow article h3');
    stage[0].textContent = '#' + entry;
    stage[1].textContent = entry === 'all' ? 'Return every row' : 'done = ' + (entry === 'done');
    stage[2].textContent = rows[entry];
    view.querySelector('h1 + p').textContent =
      'The user selects ' + entry + '. Which rows reach the renderer?';
    view.querySelectorAll('.flow article p')[1].textContent =
      'The selected filter runs on the full cached list.';
    view.querySelector('.callout').innerHTML =
      '<strong>Result</strong>' + rows[entry] + '. Changing the tab filter makes no HTTP request.';
  }
  if (id === 'create' || id === 'undo') {
    view.querySelector('.flow').before(compareRuns(id));
    view
      .querySelector('.flow')
      .insertAdjacentHTML('beforebegin', '<h2>Follow the successful request</h2>');
  }
  if (entry && s.run) {
    const record = fixture.runs[s.run][entry];
    if (['file', 'response'].includes(entry) && record)
      view.insertAdjacentHTML(
        'afterbegin',
        `<div class="callout"><strong>Selected ${entry === 'file' ? 'stored record' : 'API response'} · ${rev}</strong>${pre(record)}</div>`,
      );
  }
}
function architecture() {
  const counts = [ui, api, tests].map((file) => fixture.sources[file].trimEnd().split('\n').length);
  view.innerHTML =
    heading(
      'Project structure',
      'Three files, one request',
      'Trace the boundary crossed when a task is added.',
    ) +
    `<div class="flow"><article><div class="cap">Browser</div><h3>HTML + DOM events</h3><p>Inline handlers use fetch. A URL hash selects the visible rows.</p>${source(ui, 119, 134)}</article><article><div class="cap">Server</div><h3>Node HTTP</h3><p>One request callback dispatches by method and path. Server closures own the list and undo buffer.</p>${source(api, 54, 69)}</article><article><div class="cap">Storage</div><h3>Local JSON file</h3><p>Node’s filesystem module writes a temporary snapshot and renames it.</p>${source(api, 1, 9)}${source(api, 33, 39)}</article></div>` +
    `<h2>Size and change risk</h2><div class="metrics">${[ui, api, tests].map((f, i) => `<div class="metric"><code>${f}</code><strong>${counts[i]} lines</strong><p>${['Page rendering and per-tab state.', 'Shared mutable state, guarded routes and disk writes.', 'Largest file. Repeated, individually named scenarios.'][i]}</p></div>`).join('')}</div>` +
    `<h2>One write, two outcomes</h2><p>The temporary-file rename protects the previous snapshot. The create route mutates memory first. A failed write leaves the new row visible to clients until restart.</p>${receipt('failed')}${source(api, 73, 78, 'Order of operations')}` +
    `<details><summary>Trace the request body into its parser</summary><p>The request stream emits chunks. The end callback resolves a string. The create route awaits that value, parses JSON, then checks the title. The shape { title?: string } is inferred from use.</p>${source(api, 46, 52, 'Callee')}${source(api, 66, 78, 'Caller')}<a href="../server-branches.html#route-66-2378">Explore branches, guards and callbacks ↗</a></details>
    <details><summary>Ownership across clients and restarts</summary><p>The tab owns its filter and undo counter. The server owns the current list and one shared undo batch. The file stores todos and nextId. Reload drops the tab’s undo offer. A second client can still use the API until a successful undo, another nonempty clear, or a server restart changes the buffer.</p>${receipt('undo')}${receipt('restart')}${source(ui, 28, 34)}${source(api, 80, 99)}</details>`;
}
function changes(which = 'feature') {
  const isFeature = which !== 'guards',
    change = fixture.changes[isFeature ? 0 : 1];
  view.innerHTML =
    heading(
      'Edit rehearsal',
      'Replay a change',
      'Predict the affected files, then reveal the patch on the same map.',
    ) +
    `<div class="actions">${link('changes/feature', 'Add one-level undo', 'btn')}${link('changes/guards', 'Tidy route guards', 'btn')}</div><h2>${esc(change.subject)}</h2><p><code>${change.parent.slice(0, 7)} → ${change.id.slice(0, 7)}</code></p><div class="metrics">${[ui, api, tests].map((f) => `<label class="metric"><input type="checkbox" value="${f}"><code>${f}</code><strong class="count">Predict</strong></label>`).join('')}</div><button id="replay" class="primary">Reveal recorded edit</button><section id="patch"></section><p class="actions"><a href="../fieldguide/index.html#bench">Try a feature edit: keep Undo through a restart ↗</a></p>`;
  document.querySelector('#replay').onclick = (e) => {
    const selections = [];
    view.querySelectorAll('.metric').forEach((card) => {
      const box = card.querySelector('input'),
        stat = change.stats.find((x) => x[2] === box.value);
      if (box.checked) selections.push(box.value);
      box.disabled = true;
      card.classList.toggle('active-file', !!stat);
      card.querySelector('.count').textContent = stat ? `+${stat[0]} / −${stat[1]}` : 'No edit';
    });
    e.target.disabled = true;
    document.querySelector('#patch').innerHTML =
      `<div class="callout"><strong>${isFeature ? 'Undo crosses three files' : 'Two files changed'}</strong>${isFeature ? 'The button calls a new route. The server merges a single shared batch. Most added lines are behavior checks.' : 'The refactor changed rendering and the order of saving and toggling. The subject gives no behavioral requirement for those changes.'}</div><p class="note">Predicted: ${selections.join(', ') || 'no files'}.</p><details><summary>Exact Git patch · ${change.id.slice(0, 7)}</summary>${pre(change.diff)}</details>` +
      (isFeature
        ? receipt('undo') + `<small>${fixture.passed} tests passed at ${rev}.</small>`
        : `<p>At ${rev}, the corrected route saves after toggling. ${link('toggle', 'Trace the current behavior ↗')}</p>`);
  };
}
function route() {
  window.leaveTrial?.();
  leaveEdit();
  const [page = 'project', entry] = location.hash.slice(1).split('/');
  const active = page || 'project';
  document.querySelectorAll('nav a').forEach((a) => {
    if (a.hash === '#' + (stories[active] ? 'project' : active)) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  if (Object.hasOwn(stories, page)) story(page, entry);
  else if (page === 'architecture') architecture();
  else if (page === 'changes') changes(entry);
  else if (page === 'trial') entry === 'guards' ? trialPage() : editPage();
  else project();
  document.title =
    (stories[page]?.name ||
      { architecture: 'Architecture', changes: 'Change replay', trial: 'Quick trial' }[page] ||
      'Project explorer') + ' · test-webapp';
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', route);
window.addEventListener('DOMContentLoaded', route);
