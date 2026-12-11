'use strict';

const main = document.querySelector('main');
const data = SNAPSHOT;
const rev = data.rev.slice(0, 7);
const base = data.runs.base;
const html = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const json = (value) => html(JSON.stringify(value, null, 2));
const ui = 'public/index.html',
  api = 'server.js',
  tests = 'test.js';
const names = {
  project: 'Overview',
  evidence: 'Evidence',
  bench: 'Edit bench',
  undo: 'Undo a clear',
  legacy: 'Load an old list',
  filter: 'Switch filters',
  save: 'Write to disk',
  change: 'Latest change',
  anatomy: 'Project anatomy',
};
const stories = {
  undo: ['Undo a clear', 'A completed task leaves the list. Where does it wait?', 'Server memory'],
  legacy: ['Load an old list', 'An older file opens today. Which ID comes next?', 'Saved file'],
  filter: ['Switch filters', 'The list gets shorter. What does the server see?', 'Browser tab'],
};
const camera = '<span class="token">Pack camera</span>';
const iconArrow = '<span class="arrow" aria-hidden="true">→</span>';
const scenarioCounts = { project: 3, undo: 3, legacy: 3, filter: 2, save: 2 };
let trail,
  root,
  page,
  query,
  params,
  selection = 0;
const patch = { read: false, write: false };
const liveMode = new URLSearchParams(location.search).get('live') === '1' && location.protocol === 'http:';
function url(parts, targetStep) {
  const search = new URLSearchParams();
  if (parts[0] === 'evidence' && query) search.set('q', query);
  for (const id of parts) {
    const step = id === parts.at(-1) && targetStep !== undefined ? targetStep : params.get(id);
    if (Number(step) > 0 && Number(step) < scenarioCounts[id]) search.set(id, step);
  }
  return '#' + parts.join('/') + (search.size ? '?' + search : '');
}
function next(id, targetStep) {
  const pos = trail.indexOf(id);
  return url(pos < 0 ? [...trail, id] : trail.slice(0, pos + 1), targetStep);
}
function related(id, label) {
  return '<a class="pill" href="' + html(next(id)) + '">' + label + ' →</a>';
}
function crumb() {
  return (
    '<div class="crumb" aria-label="Reading path">' +
    trail
      .map((id, i) =>
        i === trail.length - 1
          ? names[id]
          : '<a href="' + html(url(trail.slice(0, i + 1))) + '">' + names[id] + '</a> / ',
      )
      .join('') +
    '</div>'
  );
}
function title(area, heading, lead) {
  return (
    '<div class="detail">' +
    crumb() +
    '<p class="eyebrow">' +
    area +
    '</p><h1>' +
    heading +
    '</h1><p class="lead">' +
    lead +
    '</p></div>'
  );
}
function art(id) {
  const art = {
    undo: camera + iconArrow + '<span class="undo-btn">↶ Undo (1)</span>',
    legacy:
      '<span class="mini-file">[ Todo, Todo ]</span>' +
      iconArrow +
      '<span class="mini-file">{ nextId,<br>　todos }</span>',
    filter:
      '<span class="mini-list"><span>All · 2</span><span class="token">Pack camera</span><span>□ Charge batteries</span></span>' +
      iconArrow +
      '<span class="mini-list"><span>Done · 1</span><span class="token">Pack camera</span></span>',
  };
  return '<div class="art ' + id + '" aria-hidden="true">' + art[id] + '</div>';
}
function preview() {
  const shots = [
    [
      'filter',
      'localhost / · captured from the app',
      '<img src="todos.png" alt="Todos showing Pack camera completed and Charge batteries active." width="512" height="212">',
    ],
    [
      'legacy',
      'GET /api/todos · 200',
      '<pre>[\n' +
        base.before.loaded.body.map((t) => '  ' + html(JSON.stringify(t))).join(',\n') +
        '\n]</pre>',
    ],
    ['save', 'todos.json · after Clear completed', '<pre>' + json(base.before.disk) + '</pre>'],
  ];
  const [id, label, content] = shots[selection];
  return (
    '<div class="preview"><div class="app-shot">' +
    steps(['Browser', 'API response', 'Saved file']) +
    '<a class="window" href="' +
    html(next(id)) +
    '" aria-label="Explore ' +
    names[id] +
    '"><span class="titlebar">' +
    label +
    '</span>' +
    content +
    '</a></div></div>'
  );
}
function overview() {
  return (
    '<div class="hero"><div><p class="eyebrow">Project field guide</p><h1>Inside Todos</h1><p class="lead">A shared to-do list with a private view in each tab. Add a task, mark it done, then clear it from everyone’s list.</p><p class="kicker">test-webapp @ ' +
    rev +
    ' · Node.js · 2 app files</p></div>' +
    preview() +
    '</div>' +
    '<div class="sectionhead"><h2>Follow a behavior</h2><a href="#evidence">Browse the evidence →</a></div><div class="cards">' +
    Object.entries(stories)
      .map(
        ([id, [name, desc]]) =>
          '<a class="card" href="#project/' +
          id +
          '">' +
          art(id) +
          '<div class="caption"><h3>' +
          name +
          '<span>↗</span></h3><p>' +
          desc +
          '</p></div></a>',
      )
      .join('') +
    '</div><div class="band"><a class="tile" href="#project/change"><p class="eyebrow">Latest change · ' +
    rev +
    '</p><h3>One chance to undo <span>↗</span></h3><p>The page offers Undo. The server holds the last cleared batch.</p></a><a class="tile" href="#project/anatomy"><p class="eyebrow">Project anatomy</p><h3>Tab → Node → JSON file <span>↗</span></h3><p>135 lines run the server. One save helper serves every mutation.</p></a></div><p class="note"><a href="../atlas/index.html#trial">Try the timed comparison</a> · Predict two outcomes from a diagram or a source excerpt.</p>'
  );
}
function lines(file, from, to) {
  return data.source[file]
    .split('\n')
    .slice(from - 1, to)
    .map((s, i) => '<span class="ln">' + String(i + from).padStart(3) + ' │ </span>' + html(s))
    .join('\n');
}
function source(label, file, from, to) {
  return (
    '<details><summary>' +
    label +
    ' · <span class="file">' +
    file +
    ':' +
    from +
    '–' +
    to +
    '</span></summary><pre>' +
    lines(file, from, to) +
    '</pre></details>'
  );
}
function panel(name, body) {
  return '<section class="panel"><h2>' + name + '</h2>' + body + '</section>';
}
function receipt(name, body) {
  return '<section class="receipt"><h2>' + name + '</h2>' + body + '</section>';
}
function box(label, value) {
  return '<div class="box"><small>' + label + '</small>' + value + '</div>';
}
function flow(...items) {
  return '<div class="flow">' + items.join(iconArrow) + '</div>';
}
function steps(options) {
  return (
    '<div class="steps" role="group" aria-label="Choose a scenario">' +
    options
      .map(
        (s, i) =>
          '<button type="button" data-step="' +
          i +
          '" aria-pressed="' +
          (i === selection) +
          '">' +
          s +
          '</button>',
      )
      .join('') +
    '</div>'
  );
}
function branch(id, text) {
  return '<a href="../server-branches.html#' + id + '">' + text + ' ↗</a>';
}
function undo() {
  const scenes = [
    [
      'After clear',
      'Undo clear (1)',
      camera,
      'Charge batteries',
      'The server keeps the removed Todo in lastCleared. The saved list contains only the active task.',
    ],
    [
      'Reload the tab',
      'Offer hidden',
      camera,
      'Charge batteries',
      'Reload resets undoCount to zero. Another client can still POST to the same server to restore Pack camera.',
    ],
    [
      'Restart the server',
      'Reloaded tab · hidden',
      'Empty batch',
      'Charge batteries',
      'Startup reads the saved list. The next undo request returns 409 because lastCleared starts empty.',
    ],
  ];
  const [, tab, ram, disk, reading] = scenes[selection];
  const value =
    ram === camera
      ? '<a aria-label="Follow Pack camera into the writer" href="' +
        html(next('save')) +
        '">' +
        camera +
        '</a>'
      : ram;
  return (
    title(
      'Behavior / server memory',
      'Where does a cleared task wait?',
      'Follow Pack camera through Clear completed. Each location owns a different piece of the result.',
    ) +
    receipt(
      'One task, three owners',
      steps(scenes.map((s) => s[0])) +
        '<div class="flow">' +
        box('Browser tab · undoCount', tab) +
        box('Node process · lastCleared', value) +
        box('todos.json · todos', disk) +
        '</div><p class="reading">' +
        reading +
        '</p>',
    ) +
    panel(
      'Follow the call',
      '<p><code>clearBtn.onclick → DELETE /api/todos?done=true → save()</code></p><p class="note">A Todo is the record with its original id, title and done flag. Undo merges the batch into the current list, then sorts by id so another client’s new task survives.</p><div class="related">' +
        related('save', 'Follow Pack camera into save()') +
        branch('route-93-3471', 'Read the Undo branch') +
        '</div>' +
        source('Caller · clear button', ui, 72, 77) +
        source('Owner · remove and restore the batch', api, 80, 100) +
        source('Test · second client adds after clear', tests, 540, 551),
    ) +
    related('bench', 'Try making Undo survive a restart')
  );
}
function legacy() {
  const id = base.before.added.body.id;
  return (
    title(
      'Behavior / saved file',
      'An old list gets its next ID',
      'This fictional two-row file uses the bare-array format documented in the repository. Both rows went through the current parser.',
    ) +
    receipt(
      'From a file to a new task',
      steps(['Open old array', 'Clear completed', 'Add another task']) +
        [
          flow(
            box('todos.json', '<code>[Todo, Todo]</code>'),
            box('Loaded in Node', camera + ' · Charge batteries'),
          ) + '<p>The highest stored id is 2. Startup sets nextId to 3.</p>',
          flow(box('Cleared', camera), box('Rewritten file', '<code>{ nextId: 3, todos: […] }</code>')) +
            '<p>The first save writes the object format. Charge batteries keeps id 2.</p>',
          flow(box('POST /api/todos', 'Print tickets'), box('201 · new Todo', 'id ' + id)) +
            '<p>Pack camera’s old id stays used. The next save advances the counter to 4.</p>',
        ][selection],
    ) +
    panel(
      'Trace the format',
      '<details><summary>Historical parser · server.js:23–30 @ 6f5605b</summary><pre>' +
        html(data.legacy) +
        '</pre></details>' +
        source('Current reader · recognize both shapes', api, 23, 30) +
        '<details><summary>Observed file immediately after clear</summary><pre>' +
        json(base.before.disk) +
        '</pre></details>' +
        source('Test · keep ids across restart', tests, 107, 131),
    ) +
    '<div class="related">' +
    related('save', 'Open the writer') +
    '</div>'
  );
}
function filter() {
  const done = selection === 1;
  return (
    title(
      'Behavior / browser tab',
      'A smaller list, in the same tab',
      'A filter lives in the URL hash. The page already holds the records it needs.',
    ) +
    receipt(
      'Switch the view',
      steps(['All', 'Done']) +
        flow(
          box('Address', '<code>/#' + (done ? 'done' : 'all') + '</code>'),
          box('Visible rows', camera + (done ? '' : ' · Charge batteries')),
          box('Requests on filter change', '0'),
        ) +
        '<p>The clear button counts completed tasks in the full cache, even when the active filter hides them.</p>',
    ) +
    panel(
      'Follow the event',
      '<p><code>hashchange → refresh() → render(visible(allTodos, current))</code></p><p class="note">allTodos is this tab’s copy of the last GET response. A mutation calls load() to fetch it again.</p><div class="related">' +
        related('undo', 'What does Clear completed remove?') +
        '</div>' +
        source('Filter rule', ui, 36, 46) +
        source('Count the cache and render the subset', ui, 63, 69) +
        source('Register the listener', ui, 133, 134) +
        source('Test · no HTTP call on hash change', tests, 302, 310),
    )
  );
}
function save() {
  const bad = selection === 1;
  return (
    title(
      'Helper / server.js',
      'Two endings for save()',
      'Caller in this recording: Clear completed. Pack camera has already moved from todos into lastCleared when the writer runs.',
    ) +
    receipt(
      'Clear ' + camera,
      steps(['Write succeeds', 'Temporary file write fails']) +
        flow(
          box(
            'DELETE /api/todos?done=true',
            'HTTP ' + (bad ? data.failure.status : base.before.clear.status),
          ),
          box('Next GET', 'Charge batteries'),
          box('Disk still contains', bad ? camera + ' · Charge batteries' : 'Charge batteries'),
        ) +
        '<p class="reading">' +
        (bad
          ? 'The error reaches the HTTP handler. A restart brings Pack camera back because the old file still contains it.'
          : 'The temporary file replaces todos.json. A restart loads the shorter list.') +
        '</p>',
    ) +
    panel(
      'What the writer owns',
      "<p><code>save() &nbsp; // persist nextId and todos together</code></p><pre>mkdirSync(dirname(dataFile), { recursive: true })\nwriteFileSync(dataFile + '.tmp', JSON.stringify({ nextId, todos }, null, 2))\nrenameSync(dataFile + '.tmp', dataFile)</pre><p class=\"note\">The failed-write probe used a directory at the temporary file path. The GET and the disk read were taken after the same 500 response.</p>" +
        source('Caller · state changes before save', api, 83, 91) +
        source('Writer', api, 36, 39) +
        source('Error response', api, 116, 119) +
        '<div class="related">' +
        branch('function-36-1252', 'Inspect generated branch summary') +
        '</div>',
    )
  );
}
function anatomy() {
  return (
    title(
      'Overview / implementation',
      'A small app with a shared writer',
      'The browser owns the view. One Node process owns the records and serves every client from the same working list.',
    ) +
    receipt(
      'One request across the boundary',
      flow(
        box('Plain HTML + inline JS', 'Add “Print tickets”'),
        box('Node HTTP route', 'POST /api/todos'),
        box('Filesystem', 'write .tmp → rename'),
      ) + '<p>After saving, Node returns the new Todo with status 201. The page fetches the list again.</p>',
    ) +
    panel(
      'Size and maintenance',
      '<div class="stats">' +
        [ui, api, tests]
          .map(
            (f) =>
              '<div class="stat"><strong>' +
              data.source[f].trimEnd().split('\n').length +
              '</strong><small>lines · ' +
              f +
              '</small></div>',
          )
          .join('') +
        '</div><p class="reading">The test file is the largest. The smaller server carries the shared state: changing save() affects add, toggle, delete, clear and undo.</p><p class="note">The temporary-file rename protects the prior file if the write fails. The in-memory edit has already happened, so clients can observe a change even after a 500 response.</p><div class="related">' +
        related('save', 'Inspect the failed write') +
        branch('route-66-2378', 'Inspect Create todo') +
        '</div>' +
        source('Dependencies · Node built-ins', api, 1, 6) +
        source('UI style · inline CSS and DOM events', ui, 7, 14) +
        source('Request · browser fetch', ui, 119, 131) +
        source('Handler · parse, validate and persist', api, 66, 79),
    )
  );
}
function change() {
  return (
    title(
      'History / cf4d015 → ' + rev,
      'One chance to undo',
      'Clear completed gained a one-level undo. The button belongs to the page, the removed records to the running server.',
    ) +
    receipt(
      'What changed',
      '<p><code>' +
        html(data.summary) +
        '</code></p><p class="note">The commit subject records the intended lifetime and empty-buffer status. The diff shows how the implementation achieves them.</p>' +
        [
          [ui, 16, 0],
          [api, 16, 2],
          [tests, 109, 1],
        ]
          .map(
            ([f, a, d]) =>
              '<div class="diffstat"><span>' +
              f +
              '</span><b style="width:' +
              ((a + d) / 110) * 100 +
              '%"></b><span>+' +
              a +
              ' / −' +
              d +
              '</span></div>',
          )
          .join(''),
    ) +
    panel(
      'Read the change',
      filesDiff() + '<div class="related">' + related('undo', 'Follow the new behavior') + '</div>',
    )
  );
}
function filesDiff() {
  return data.diff
    .split(/(?=^diff --git )/m)
    .filter(Boolean)
    .map((diff) => {
      const f = diff.split('\n')[0].split(' b/')[1];
      return '<details><summary>Patch · ' + html(f) + '</summary><pre>' + html(diff) + '</pre></details>';
    })
    .join('');
}
const entries = [
  [
    'undo',
    'Undo clear (1)',
    'Visible control',
    'The tab offers a count. The server holds the removed records.',
    'recover restore missing disappeared accidentally deleted finished task another client bring back button',
  ],
  [
    'save',
    'HTTP 500 after Clear completed',
    'API response',
    'The next GET and the saved file disagree after a failed write.',
    'error failed saving disk storage crash mismatch gone still removed response failure temporary',
    1,
  ],
  [
    'legacy',
    '[{"id":1,"title":"Pack camera",…}]',
    'Stored record',
    'A legacy bare array goes through the current startup parser.',
    'old import row backward compatibility older id counter file startup data history',
  ],
  [
    'filter',
    '/#done',
    'Browser address',
    'The hash filters the tab’s cached list without fetching.',
    'finished completed view visible network request offline filter switch local tabs',
    1,
  ],
  [
    'undo',
    '409 · nothing to undo',
    'API response',
    'Restarting Node discards the server’s pending undo batch.',
    'restart reboot recovery restore memory empty conflict lost missing process',
    2,
  ],
  [
    'change',
    rev + ' · undo last clear',
    'Git commit',
    'Three files changed together to add and test Undo.',
    'history changed intention added feature why last patch diff ai',
  ],
  [
    'anatomy',
    'POST /api/todos → 201',
    'API response',
    'The form calls the Node handler, which saves the Todo to a file.',
    'architecture add create new task dependencies frameworks code quality maintain size',
  ],
];
function results() {
  const words = query.toLowerCase().match(/[\p{L}\d]+/gu) || [];
  const skip = new Set(
    'a an the of is it to in my after why how what where who when can does do did was are there i went that on for and with'.split(
      ' ',
    ),
  );
  const terms = words.filter((w) => !skip.has(w));
  const matches = entries
    .map(([id, label, kind, hint, aliases, step = 0]) => {
      const fields = [label, hint, aliases].map((s) => s.toLowerCase());
      const score = terms.reduce(
        (n, w) =>
          n +
          (fields[0].includes(w) ? 3 : 0) +
          (fields[1].includes(w) ? 2 : 0) +
          (fields[2].includes(w) ? 1 : 0),
        0,
      );
      return { id, label, kind, hint, score, step };
    })
    .filter((row) => !terms.length || row.score)
    .sort((a, b) => b.score - a.score);
  return (
    matches
      .map(
        ({ id, label, kind, hint, step }) =>
          '<a class="result" href="' +
          html(next(id, step)) +
          '"><span class="file">' +
          kind +
          '</span><h3>' +
          html(label) +
          '</h3><small>' +
          hint +
          '</small></a>',
      )
      .join('') ||
    '<p>No matching evidence in this fixture. Try “restart”, “old file”, or “failed write”.</p>'
  );
}
function evidence() {
  return (
    title(
      'Evidence / test-webapp',
      'Start with something you recognize',
      'Pick a control, response, record or change. Each takes you to the behavior that produced it.',
    ) +
    '<label for="search">Find a relationship</label><input class="search" type="search" id="search" placeholder="e.g. missing task after reboot" value="' +
    html(query) +
    '"><div id="results" class="catalog">' +
    results() +
    '</div>'
  );
}
function benchResult() {
  const key = patch.read ? (patch.write ? 'both' : 'read') : patch.write ? 'write' : 'base';
  const run = data.runs[key];
  const success = run.after.undo.status === 204;
  const hint = {
    base: 'The batch existed only in the first process.',
    write: 'The batch reaches the file. Startup ignores it.',
    read: 'Startup looks for a saved batch. The writer left it out.',
    both: 'The second process restores the original task and keeps the new task. A further restart and undo returns 409.',
  }[key];
  return (
    receipt(
      'After the restart',
      flow(
        box('Saved undo batch', run.before.disk.lastCleared ? camera : 'Absent'),
        box('POST /api/undo-clear', 'HTTP ' + run.after.undo.status),
        box(
          'GET /api/todos',
          run.after.list.body.map((t) => (t.id === 1 ? camera : html(t.title))).join('<br>'),
        ),
      ) +
        '<p class="reading">' +
        hint +
        '</p><p class="readout">' +
        (success ? '✓ Feature check passed' : '× Feature check failed') +
        ' · ' +
        run.pass +
        '/30 original tests passed</p>',
    ) +
    panel(
      'Inspect this version',
      '<p class="note">Recorded from an isolated copy with these exact edits. The two controls select among four executed versions.</p>' +
        (run.diff
          ? '<details><summary>Show selected patch · server.js</summary><pre>' +
            html(run.diff) +
            '</pre></details>'
          : source('Baseline startup and writer', api, 23, 39)) +
        '<details><summary>Observed disk record after clear</summary><pre>' +
        json(run.before.disk) +
        '</pre></details><details><summary>Observed API response after restart and undo</summary><pre>' +
        json(run.after) +
        '</pre></details>' +
        source('Existing test · restart occurs after a successful undo', tests, 525, 537),
    )
  );
}
function bench() {
  if (liveMode) return '<div class="live-mast"><p class="eyebrow">test-webapp · edit bench</p><h1>Live change review</h1></div>' +
    '<section id="editor-output" class="panel" aria-live="polite">Reading the working copy…</section>';
  return (
    title(
      'Fictional feature / API',
      'Keep Undo through a restart',
      'A client clears Pack camera. Another adds Print tickets. Restart Node, then ask the API to undo the clear once. Both tasks should be present.',
    ) +
    panel(
      'Try the recorded edits',
      '<div class="options"><label><input type="checkbox" data-patch="write"' +
        (patch.write ? ' checked' : '') +
        '>Save the cleared batch to disk</label><label><input type="checkbox" data-patch="read"' +
        (patch.read ? ' checked' : '') +
        '>Read it back on startup</label></div>',
    ) +
    '<div id="bench-result" aria-live="polite">' +
    benchResult() +
    '</div>' +
    panel(
      'Open the live change review',
      '<p>From the HarnessTools repository, launch a disposable copy with the Undo patch already applied.</p><pre>python3 aiblob/demo/fieldguide_live.py --example</pre>',
    )
  );
}
const views = { project: overview, evidence, undo, save, legacy, filter, change, anatomy, bench };
function render() {
  main.innerHTML = views[page]();
  if (liveMode) refreshEdits();
  document.title = names[page] + ' · Inside Todos';
  document.querySelectorAll('nav a').forEach((a) => {
    if (a.hash === '#' + root) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
}
function navigate() {
  const [path = '', search = ''] = location.hash.slice(1).split('?');
  trail = path.split('/').filter(Boolean);
  if (!['project', 'evidence', 'bench'].includes(trail[0]) || trail.some((id) => !Object.hasOwn(views, id)))
    trail = ['project'];
  root = trail[0];
  page = trail.at(-1);
  params = new URLSearchParams(search);
  query = params.get('q') || '';
  const step = Number(params.get(page));
  selection = Number.isInteger(step) && step >= 0 && step < scenarioCounts[page] ? step : 0;
  render();
  main.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
main.addEventListener('input', (event) => {
  if (event.target.id === 'search') {
    query = event.target.value;
    history.replaceState(null, '', url(trail));
    document.getElementById('results').innerHTML = results();
  } else if (event.target.dataset.patch) {
    patch[event.target.dataset.patch] = event.target.checked;
    document.getElementById('bench-result').innerHTML = benchResult();
  }
});
main.addEventListener('click', (event) => {
  if (event.target.closest('[data-replay]')) return runLiveReplay();
  const btn = event.target.closest('button[data-step]');
  if (!btn) return;
  selection = Number(btn.dataset.step);
  params.set(page, selection);
  history.replaceState(null, '', url(trail));
  render();
  main.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
});
if (liveMode) window.setInterval(refreshEdits, 180);
window.addEventListener('hashchange', navigate);
navigate();
