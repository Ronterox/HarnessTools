// Both arms use the same save, probe, rendering frames, prompt and answer form.
const editKey = 'aiblob.atlas.edit-flash.v1';
const editBuild = 'atlas-edit-1';
const answerFields = {
  what: 'What changed, and where?',
  prediction: 'What would the client receive before and after?',
  reason: 'Which operation or cue supports your prediction?',
};
const ratingOptions = ['Unscored', 'Correct', 'Miss', 'Unknown'];
let editRun,
  activeFlash,
  preparing = false;
const editItem = () => editRun.items[editRun.index];
const editHere = () => location.hash === '#trial';
const editNow = () => performance.now();
function storedEdit() {
  try {
    return JSON.parse(localStorage.getItem(editKey));
  } catch {
    return null;
  }
}
function persistEdit() {
  try {
    localStorage.setItem(editKey, JSON.stringify(editRun));
  } catch {}
}
async function editAPI(endpoint, method = 'GET') {
  const res = await fetch('./edit-trial/' + endpoint, { method, cache: 'no-store' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  return res.json();
}
async function calibrate() {
  // The server's monotonic stamp fell somewhere between these two client readings.
  const samples = [];
  for (let i = 0; i < 3; i++) {
    const start = editNow();
    const { serverMs } = await editAPI('clock');
    const end = editNow();
    samples.push({ low: serverMs - end, high: serverMs - start, rtt: end - start });
  }
  return samples.sort((a, b) => a.rtt - b.rtt)[0];
}
function editIntro(last) {
  view.innerHTML =
    heading(
      'Paired trial',
      'Read the next edit',
      'You’ll see two scripted edits to a disposable copy of test-webapp for one second each. Read the task and the client input before starting each save.',
    ) +
    `<div class="panel trial"><label for="edit-familiar">Prior familiarity with these edits</label><select id="edit-familiar"><option>New to these edits</option><option>Already seen these edits</option><option>Know the fixture only</option></select><div class="actions"><button class="primary" id="edit-start">Start edit trial</button>${last ? '<button id="edit-previous">Open last report</button>' : ''}</div><p id="edit-error" role="status"></p></div><p class="actions">${link('trial/guards', 'Open the earlier ten-second guard trial')}</p>`;
  document.querySelector('#edit-start').onclick = async (e) => {
    const button = e.target;
    button.disabled = true;
    const familiarity = document.querySelector('#edit-familiar').value;
    const arm = last ? (last.arm + 1) % 8 : crypto.getRandomValues(new Uint32Array(1))[0] % 8;
    try {
      const tasks = await editAPI('setup/' + arm);
      if (!editHere() || !button.isConnected) return;
      editRun = {
        id: crypto.randomUUID(),
        build: editBuild,
        revision: fixture.revision,
        started: new Date().toISOString(),
        familiarity,
        arm,
        index: 0,
        phase: 'ready',
        items: tasks.map((task) => ({
          ...task,
          ratings: { what: 'Unscored', prediction: 'Unscored', reason: 'Unscored' },
        })),
      };
      persistEdit();
      editPage();
    } catch {
      if (!button.isConnected) return;
      document.querySelector('#edit-error').innerHTML =
        'The timed save needs the local study server. Run <code>python3 aiblob/study_server.py --port 8799</code> from the repository root, then <a href="http://127.0.0.1:8799/atlas/#trial">open the edit trial</a>.';
      button.disabled = false;
    }
  };
  if (last)
    document.querySelector('#edit-previous').onclick = () => {
      editRun = last;
      editPage();
    };
}
function promptBlock(item) {
  const input = item.probe;
  const seed = input.seed.map((t) => `#${t.id} ${t.title}`).join(', ');
  return `<p><b>Assigned edit</b> · ${esc(item.brief)}</p><p><b>Probe</b> · <code>${esc(input.method + ' ' + input.path)}</code> with saved rows ${esc(seed)}, in that order.</p>`;
}
function answerScreen() {
  const item = editItem();
  view.innerHTML = `<section class="trial"><div class="cap">First answer · ${item.presentation}</div><h2>What did the edit do?</h2>${promptBlock(item)}${item.timing?.invalid ? '<p class="note">The exposure was interrupted or outside timing tolerance. Your answer will be retained separately.</p>' : ''}<form id="edit-answer"><label>Did the client’s response change? <select required name="judgment"><option value="">Choose</option><option>Changed</option><option>Same</option><option>Unknown</option></select></label>${Object.entries(
    answerFields,
  )
    .map(
      ([key, label]) =>
        `<label>${label}<textarea required name="${key}" placeholder="Write Unknown if you could not tell."></textarea></label>`,
    )
    .join('')}<button class="primary">Lock first answer</button></form></section>`;
  const form = document.querySelector('#edit-answer');
  for (const [name, value] of Object.entries(item.draft || {})) form.elements[name].value = value;
  form.oninput = () => {
    item.draft = Object.fromEntries(new FormData(form));
    persistEdit();
  };
  form.onsubmit = (e) => {
    e.preventDefault();
    const answer = Object.fromEntries(new FormData(form));
    if (Object.values(answer).some((value) => !value.trim())) return;
    item.answer = answer;
    delete item.draft;
    item.answeredAt = new Date().toISOString();
    editRun.phase = 'locked';
    persistEdit();
    editPage();
  };
}
function editGrade(item) {
  if (!item.answer || !item.evidence) return 'Incomplete';
  if (item.answer.judgment === 'Unknown') return 'Unknown';
  if (item.answer.judgment === 'Changed') return item.evidence.changed ? 'Hit' : 'False alarm';
  return item.evidence.changed ? 'Miss' : 'Correct rejection';
}
function editCounts(items) {
  const rows = {};
  for (const item of items) {
    const row = (rows[item.presentation] ??= {
      Hit: 0,
      Miss: 0,
      'False alarm': 0,
      'Correct rejection': 0,
      Unknown: 0,
      Incomplete: 0,
      Invalid: 0,
      late: 0,
      uncertain: 0,
    });
    if (item.timing?.latencyVerdict === 'late') row.late++;
    if (item.timing?.latencyVerdict === 'uncertain') row.uncertain++;
    row[item.timing?.invalid ? 'Invalid' : editGrade(item)]++;
    row.jointPass ??= 0;
    row.awaitingScores ??= 0;
    if (item.answer && !item.timing?.invalid && item.timing?.latencyVerdict === 'within 1 s') {
      const ratings = Object.values(item.ratings);
      if (ratings.includes('Unscored')) row.awaitingScores++;
      else if (
        ['Hit', 'Correct rejection'].includes(editGrade(item)) &&
        ratings.every((x) => x === 'Correct')
      )
        row.jointPass++;
    }
  }
  return rows;
}
function evidenceBlock(item) {
  if (!item.evidence) return '<p>Evidence was unavailable when the run stopped.</p>';
  const e = item.evidence;
  return `<details><summary>Exact evidence · ${esc(e.file)} @ ${esc(e.revision.slice(0, 7))}</summary>${pre(e.diff)}<p>Actual HTTP responses from separate processes seeded with the same rows</p>${pre({ before: e.before, after: e.after })}<small>Edited file SHA-256 · ${esc(e.editedSha256)}</small></details>`;
}
function timingText(t) {
  if (!t) return 'No visible edit recorded.';
  const ms = (x) => (Number.isFinite(x) ? x.toFixed(1) : '—');
  return `Save to visible ${ms(t.latencyLowMs)}–${ms(t.latencyHighMs)} ms (${t.latencyVerdict || 'unmeasured'}). First exposure ${ms(t.exposureMs)} ms.${t.invalid ? ' Excluded: ' + t.invalid + '.' : ''}`;
}
function reportItem(item, i) {
  const e = item.evidence;
  return (
    `<article class="panel"><div class="cap">${item.presentation} · case ${i + 1}</div><h2>${editGrade(item)}</h2>${promptBlock(item)}<p>${esc(timingText(item.timing))}</p>` +
    (item.answer ? `<p>First judgment · ${esc(item.answer.judgment)}</p>` : '') +
    Object.entries(answerFields)
      .map(
        ([key, label]) =>
          `<div><b>${label}</b><p>${esc(item.answer?.[key] ?? 'Unanswered')}</p>${e ? `<p class="note">Key · ${esc(e[key])}</p>` : ''}<label>Reviewer score <select data-item="${i}" data-rating="${key}">${ratingOptions.map((x) => `<option${item.ratings[key] === x ? ' selected' : ''}>${x}</option>`).join('')}</select></label></div>`,
      )
      .join('') +
    evidenceBlock(item) +
    '</article>'
  );
}
function exportEdit() {
  download({ ...editRun, counts: editCounts(editRun.items), exportedAt: new Date().toISOString() });
}
function editPage() {
  const last = storedEdit();
  if (!editRun && last && last.phase !== 'done') editRun = last;
  if (!editRun) {
    editIntro(last);
    return;
  }
  const item = editItem();
  if (editRun.phase === 'flashing' && !activeFlash) {
    item.timing = { ...item.timing, invalid: 'page left before masking' };
    editRun.phase = 'answer';
    persistEdit();
  }
  if (editRun.phase === 'done') {
    view.innerHTML =
      heading(
        'First-pass report',
        'Score the two reads',
        'Grade the identified change, prediction and reason independently against the executed fixture.',
      ) +
      editRun.items.map(reportItem).join('') +
      `<h2>Detection counts by view</h2><p class="note">A joint pass requires a visible update within one second, a valid exposure, the correct judgment and full credit on all three answers.</p><div id="edit-counts">${pre(editCounts(editRun.items))}</div><div class="actions"><button id="edit-export">Download report</button><button id="edit-new">New pair</button></div>`;
    view.querySelectorAll('[data-rating]').forEach(
      (el) =>
        (el.onchange = () => {
          editRun.items[el.dataset.item].ratings[el.dataset.rating] = el.value;
          persistEdit();
          document.querySelector('#edit-counts').innerHTML = pre(editCounts(editRun.items));
        }),
    );
    document.querySelector('#edit-export').onclick = exportEdit;
    document.querySelector('#edit-new').onclick = () => {
      editRun = null;
      editIntro(last);
    };
  } else if (editRun.phase === 'answer') answerScreen();
  else if (editRun.phase === 'locked') {
    view.innerHTML =
      heading('First answer locked', 'Answer recorded') +
      evidenceBlock(item) +
      `<div class="actions"><button class="primary" id="edit-next">${editRun.index === 0 ? 'Prepare next edit' : 'See scores and evidence'}</button><button id="edit-export">Download progress</button></div>`;
    document.querySelector('#edit-export').onclick = exportEdit;
    document.querySelector('#edit-next').onclick = () => {
      if (editRun.index === 0) {
        editRun.index = 1;
        editRun.phase = 'ready';
      } else {
        editRun.phase = 'done';
        editRun.finished = new Date().toISOString();
      }
      persistEdit();
      editPage();
    };
  } else {
    view.innerHTML = `<section class="trial"><div class="cap">Save ${editRun.index + 1} of 2 · ${item.presentation}</div><h2>Read the brief</h2>${promptBlock(item)}<div class="actions"><button id="edit-save" class="primary">Save edit and watch</button></div><p id="edit-status" role="status"></p></section>`;
    document.querySelector('#edit-save').onclick = beginFlash;
  }
}
function maskFlash(reason) {
  if (!activeFlash) return;
  const flash = activeFlash,
    t = flash.item.timing;
  cancelAnimationFrame(flash.frame);
  if (flash.panel) flash.panel.hidden = true;
  if (t.visibleAt != null) {
    t.maskedAt = editNow();
    t.exposureMs = t.maskedAt - t.visibleAt;
  }
  if (reason) t.invalid = reason;
  else if (
    t.exposureMs < 1000 ||
    t.exposureMs > 1050 ||
    t.confirmedAt == null ||
    t.confirmedAt - t.visibleAt > 50
  )
    t.invalid = 'frame timing outside tolerance';
  editRun.phase = 'answer';
  activeFlash = null;
  persistEdit();
  if (editHere()) answerScreen();
}
function leaveEdit() {
  if (activeFlash) maskFlash('navigation or loss of visibility');
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) leaveEdit();
});
window.addEventListener('pagehide', leaveEdit);
window.addEventListener('blur', leaveEdit);
async function beginFlash(e) {
  if (preparing || activeFlash || document.hidden) return;
  const button = e.currentTarget,
    item = editItem();
  preparing = true;
  button.disabled = true;
  try {
    const offset = await calibrate();
    if (!button.isConnected || document.hidden) return;
    view.innerHTML =
      '<section id="flash-stage" class="trial"><div class="cap">Incoming edit</div><div id="flash-panel" class="panel" hidden></div></section>';
    window.scrollTo(0, 0);
    item.timing = { clockOffset: offset, clockOriginMs: performance.timeOrigin };
    editRun.phase = 'flashing';
    persistEdit();
    const flash = { item, panel: document.querySelector('#flash-panel') };
    activeFlash = flash;
    const result = await editAPI('save/' + editRun.arm + '/' + editRun.index, 'POST');
    // A hidden tab can interrupt while the HTTP request is still running.
    item.evidence = result.evidence;
    item.glance = result.glance;
    const t = item.timing;
    t.savedServerMs = result.savedMs;
    t.preparedServerMs = result.preparedMs;
    persistEdit();
    if (activeFlash !== flash) {
      if (editHere() && ['locked', 'done'].includes(editRun.phase)) editPage();
      return;
    }
    const panel = flash.panel;
    panel.innerHTML =
      item.presentation === 'Git diff'
        ? pre(result.glance)
        : `<div class="cap">server.js</div>${result.glance.map(([area, oldValue, newValue]) => `<div class="edit-row"><b>${esc(area)}</b><code>${esc(oldValue)}</code> → <code>${esc(newValue)}</code></div>`).join('')}`;
    // DOM changes in a rAF are submitted for that frame's paint. The following
    // rAF brackets onset; physical display scanout is outside the browser API.
    function frame() {
      if (document.hidden) {
        maskFlash('hidden tab');
        return;
      }
      if (t.visibleAt == null) {
        panel.hidden = false;
        t.visibleAt = editNow();
        const box = panel.getBoundingClientRect(),
          code = panel.querySelector('pre');
        if (
          box.bottom > innerHeight ||
          box.right > innerWidth ||
          (code && code.scrollWidth > code.clientWidth + 1)
        ) {
          maskFlash('stimulus clipped by viewport');
          return;
        }
      } else if (t.confirmedAt == null) {
        t.confirmedAt = editNow();
        t.latencyLowMs = t.visibleAt + offset.low - result.savedMs;
        t.latencyHighMs = t.confirmedAt + offset.high - result.savedMs;
        t.latencyVerdict =
          t.latencyLowMs < 0
            ? 'uncertain'
            : t.latencyHighMs <= 1000
              ? 'within 1 s'
              : t.latencyLowMs > 1000
                ? 'late'
                : 'uncertain';
      }
      if (editNow() - t.visibleAt >= 1000) {
        maskFlash();
        return;
      }
      flash.frame = requestAnimationFrame(frame);
    }
    flash.frame = requestAnimationFrame(frame);
  } catch {
    if (activeFlash) {
      maskFlash('save or evidence failed');
    } else if (button.isConnected) {
      document.querySelector('#edit-status').textContent =
        'The local study server could not prepare the edit. Try again.';
    }
  } finally {
    preparing = false;
    button.disabled = false;
  }
}
