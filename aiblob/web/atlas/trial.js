// A paired comparison of two short guards, including revisits and visible time.
const cases = {
  blank: {
    prompt:
      'A client sends a title containing only spaces. What status comes back, and what happens to the existing list?',
    lines: [73, 78],
    path: ['Trim the title → empty string', 'Empty title → return 400', 'Otherwise → append and save'],
    expected: '400. The list stays the same because the guard exits before the push.',
  },
  empty: {
    prompt:
      'A client requests an undo when the saved batch is empty. What status comes back, and what happens to the existing list?',
    lines: [93, 99],
    path: ['Inspect batch → zero rows', 'Empty batch → return 409', 'Otherwise → merge and save'],
    expected: '409. The list stays the same because the guard exits before the merge.',
  },
};
const reportKey = 'aiblob.atlas.lastTrial.v1',
  boot = performance.now(),
  trail = [];
let trial = null,
  timer = null,
  since = null,
  visibleStart = document.hidden ? null : boot,
  visibleTotal = 0;
const visibleMs = () =>
  Math.round(visibleTotal + (visibleStart === null ? 0 : performance.now() - visibleStart));
function log(action, detail) {
  trail.push({ visibleMs: visibleMs(), ms: Math.round(performance.now() - boot), action, detail });
}
window.addEventListener('DOMContentLoaded', () => log('opened', location.hash || '#project'));
window.addEventListener('hashchange', () => log('view', location.hash || '#project'));
document.addEventListener('input', (e) => {
  if (e.target.id === 'search') log('search', e.target.value);
});
document.addEventListener('click', (e) => {
  const target = e.target.closest('a,summary,button,input[type=checkbox]');
  if (target) log('selected', target.getAttribute('href') || target.textContent.trim() || target.value);
});
function readSaved() {
  try {
    return JSON.parse(localStorage.getItem(reportKey));
  } catch {
    return null;
  }
}
function save() {
  try {
    localStorage.setItem(reportKey, JSON.stringify(trial));
  } catch {}
}
function settle() {
  if (since !== null) {
    trial.items[trial.index][trial.stage + 'Ms'] += performance.now() - since;
    since = null;
  }
}
function resumeClock() {
  if (trial && trial.stage !== 'done' && !document.hidden && location.hash === '#trial/guards')
    since = performance.now();
}
window.leaveTrial = () => {
  settle();
  clearInterval(timer);
  if (trial) save();
};
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    settle();
    visibleTotal = visibleMs();
    visibleStart = null;
    if (trial) save();
  } else {
    visibleStart = performance.now();
    resumeClock();
  }
  log(document.hidden ? 'hidden' : 'visible', location.hash);
  if (trial && trial.stage !== 'done')
    trial.items[trial.index].events.push({
      action: document.hidden ? 'hidden' : 'visible',
      at: new Date().toISOString(),
    });
});
window.addEventListener('pagehide', () => {
  settle();
  if (trial) save();
});
function download(report) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }),
  );
  const a = document.createElement('a');
  a.href = url;
  a.download = 'aiblob-trial-' + report.id + '.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function trialPage() {
  if (trial) {
    renderTrial();
    return;
  }
  const last = readSaved();
  view.innerHTML =
    heading(
      'Concept evaluation',
      'Try the ten-second read',
      'Compare a behavior diagram with a source excerpt on two different guards. Each view closes after ten visible seconds. You can answer sooner.',
    ) +
    '<div class="panel trial"><label for="familiar">Have you seen this fixture or its answers?</label><select id="familiar"><option>First encounter</option><option>Explored this demo</option><option>Know the implementation</option></select><label for="noticed">What did you notice first when you opened the project?</label><textarea id="noticed" placeholder="Describe the cue in your own words."></textarea><div class="actions"><button class="primary" id="begin">Start paired trial</button>' +
    (last ? '<button id="previous">Open saved run</button>' : '') +
    '</div></div>';
  document.querySelector('#begin').onclick = () => {
    const diagramFirst = last ? !last.diagramFirst : Math.random() < 0.5;
    const order = Math.random() < 0.5 ? ['blank', 'empty'] : ['empty', 'blank'];
    trial = {
      id: crypto.randomUUID(),
      build: 'atlas-1',
      revision: fixture.revision,
      started: new Date().toISOString(),
      familiarity: document.querySelector('#familiar').value,
      noticed: document.querySelector('#noticed').value,
      discovery: trail.slice(),
      diagramFirst,
      index: 0,
      stage: 'expose',
      items: order.map((id, i) => ({
        id,
        objectives: ['D8', 'N8'],
        view: (i === 0) === diagramFirst ? 'Diagram' : 'Source',
        prompt: cases[id].prompt,
        expected: cases[id].expected,
        evidence: 'server.js L' + cases[id].lines.join('–') + ' @ ' + rev,
        run: fixture.runs[id],
        exposeMs: 0,
        answerMs: 0,
        revisits: 0,
        answer: '',
        basis: 'Unspecified',
        score: 'Unscored',
        events: [],
      })),
    };
    renderTrial();
  };
  if (last)
    document.querySelector('#previous').onclick = () => {
      trial = last;
      if (trial.stage !== 'done')
        trial.items[trial.index].events.push({
          action: 'resumed from saved report',
          at: new Date().toISOString(),
        });
      renderTrial();
    };
}
function renderTrial() {
  clearInterval(timer);
  settle();
  if (trial.stage === 'done') {
    view.innerHTML =
      heading(
        'Trial record',
        'Compare your reads',
        'Score each answer against the captured run. Record a miss even when you reached the right view.',
      ) +
      trial.items
        .map(
          (item, i) =>
            `<div class="panel"><div class="cap">${item.view} · ${item.id}</div><h2>${esc(item.prompt)}</h2><p><b>Your answer</b> · ${esc(item.answer)}</p><p><b>Reference</b> · ${esc(item.expected)}</p><p class="note">${(item.exposeMs / 1000).toFixed(1)} s viewing · ${(item.answerMs / 1000).toFixed(1)} s answering · ${item.revisits} revisits · ${esc(item.basis)}</p>${receipt(item.id)}${source(api, ...cases[item.id].lines)}<label>Reviewer score <select data-score="${i}">${['Unscored', 'Correct', 'Partial', 'Miss'].map((x) => '<option' + (x === item.score ? ' selected' : '') + '>' + x + '</option>').join('')}</select></label></div>`,
        )
        .join('') +
      '<div class="actions"><button class="primary" id="export">Download trial JSON</button><button id="again">New trial</button></div>';
    view.querySelectorAll('[data-score]').forEach(
      (el) =>
        (el.onchange = () => {
          trial.items[el.dataset.score].score = el.value;
          save();
        }),
    );
    document.querySelector('#export').onclick = () => download(trial);
    document.querySelector('#again').onclick = () => {
      trial = null;
      trialPage();
    };
    save();
    return;
  }
  const item = trial.items[trial.index],
    c = cases[item.id],
    expose = trial.stage === 'expose';
  view.innerHTML =
    `<div class="trial"><div class="cap">Case ${trial.index + 1} of 2 · ${item.view}</div><h2>${esc(item.prompt)}</h2>` +
    (expose
      ? `<div class="panel"><span class="clock" id="clock"></span><small>Fixture ${rev}</small>${item.view === 'Source' ? pre(snippet(api, ...c.lines)) : '<div class="diagram">' + c.path.map((x) => '<b>' + x + '</b>').join(' → ') + '</div>'}<div class="actions"><button id="hide">Answer now</button></div></div>`
      : `<label for="answer">What did you predict, and what told you?</label><textarea id="answer">${esc(item.answer)}</textarea><label for="basis">How did you reach your answer?</label><select id="basis">${['Unspecified', 'Evidence', 'Prior knowledge', 'Inference', 'Elimination', 'Guess', 'Cannot tell'].map((x) => '<option' + (x === item.basis ? ' selected' : '') + '>' + x + '</option>').join('')}</select><div class="actions"><button class="primary" id="submit">Record answer</button><button id="revisit">Look again</button></div>`) +
    `</div>`;
  resumeClock();
  save();
  if (expose) {
    const deadline = (item.exposureStart || 0) + 10000;
    function hide(reason) {
      settle();
      item.events.push({
        action: reason,
        at: new Date().toISOString(),
        exposeMs: Math.round(item.exposeMs),
      });
      trial.stage = 'answer';
      renderTrial();
    }
    function tick() {
      const remaining = deadline - item.exposeMs - (since === null ? 0 : performance.now() - since);
      if (remaining <= 0) {
        hide('timed hide');
        return;
      }
      document.querySelector('#clock').textContent = (remaining / 1000).toFixed(1) + ' s';
    }
    document.querySelector('#hide').onclick = () => hide('answer now');
    timer = setInterval(tick, 80);
    tick();
  } else {
    const input = document.querySelector('#answer'),
      basis = document.querySelector('#basis');
    input.oninput = () => {
      item.answer = input.value;
      save();
    };
    basis.onchange = () => {
      item.basis = basis.value;
      save();
    };
    document.querySelector('#revisit').onclick = () => {
      settle();
      item.revisits++;
      item.exposureStart = item.exposeMs;
      item.events.push({ action: 'revisit', at: new Date().toISOString() });
      trial.stage = 'expose';
      renderTrial();
    };
    document.querySelector('#submit').onclick = () => {
      if (!input.value.trim()) {
        input.focus();
        return;
      }
      settle();
      item.events.push({ action: 'submitted', at: new Date().toISOString() });
      if (trial.index === 0) {
        trial.index++;
        trial.stage = 'expose';
      } else {
        trial.stage = 'done';
        trial.finished = new Date().toISOString();
        trial.trace = trail.slice();
      }
      renderTrial();
    };
  }
}
