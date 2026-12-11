// Live evidence is tied to the complete captured tree; the offline examples live in guide.js.
let latestView,
  lastLiveKey,
  replay,
  runningVersion,
  replayError,
  fetchingEdits = false;
const familyNames = {
  undo: 'Undo after a server restart',
  'list-order': 'Order in the shared list',
  'health-type': 'Health response type',
};
function fileDiff(change, expanded = false) {
  const tags = [change.kind, change.untracked && 'untracked', change.outside && 'outside focus'].filter(
    Boolean,
  );
  return (
    '<details' +
    (expanded ? ' open' : '') +
    '><summary><code>' +
    html(change.file) +
    '</code> · ' +
    tags.join(' · ') +
    '</summary><p class="note">' +
    html(change.scopes.join(' · ') || 'No mapped feature in this file') +
    '</p>' +
    (change.diff ? '<pre>' + html(change.diff) + '</pre>' : '') +
    '<details><summary>File identity before and after</summary><pre>' +
    json({ before: change.before, after: change.after }) +
    '</pre></details></details>'
  );
}
function outcome(family, result) {
  if (result.error) return 'Unknown · ' + result.error;
  if (family === 'undo') {
    const list = result.list;
    return (
      'HTTP ' +
      result.undo.status +
      ' · ' +
      (Array.isArray(list.body)
        ? list.body.map((t) => t.title).join(', ') || 'empty list'
        : JSON.stringify(list.body))
    );
  }
  if (family === 'list-order' && Array.isArray(result.body))
    return 'HTTP ' + result.status + ' · ' + result.body.map((t) => t.title).join(' → ');
  return 'HTTP ' + result.status + ' · ' + JSON.stringify(result.body);
}
function consequence(key, report) {
  const before = report.before[key],
    after = report.after[key],
    rule = report.rules[key];
  const outputOnly = (r) => (key === 'undo' ? [r.undo, r.list] : r);
  const equal = (x, y) => JSON.stringify(outputOnly(x)) === JSON.stringify(outputOnly(y));
  const known = !before.error && !after.error;
  const change = latestView.changes.find((c) => c.file === rule?.file);
  const undoSteps =
    'Clear Pack camera → add Print tickets → restart Node → POST /api/undo-clear → read the list.';
  let ruleText = '';
  if (rule) {
    const reverted = rule.reverted;
    const controlled = known && !reverted.error && equal(before, reverted);
    const label = controlled ? 'Observed with this rule reverted' : 'Rule replay';
    ruleText =
      '<p class="note"><b>' +
      label +
      '</b> · ' +
      html(outcome(key, reverted)) +
      '</p><p><code>' +
      html(rule.file) +
      ':' +
      rule.line +
      '</code></p><pre>' +
      html(rule.old + '\n→ ' + rule.new) +
      '</pre>';
    if (controlled) ruleText += '<p><b>Inferred from the code</b> · ' + html(rule.reason) + '</p>';
    if (controlled && !equal(before, after))
      ruleText += '<p>Reverting this expression alone restored the baseline outcome in this check.</p>';
    if (change) ruleText += fileDiff(change);
  }
  return (
    '<article class="consequence"><h3>' +
    html(familyNames[key]) +
    '</h3>' +
    (key === 'undo' ? '<p class="note">' + undoSteps + '</p>' : '') +
    '<p><b>' +
    (known ? 'Observed' : 'Unknown') +
    '</b> · ' +
    (known
      ? equal(before, after)
        ? 'Same response on this input.'
        : key === 'undo' &&
            before.undo.status === 409 &&
            after.undo.status === 204 &&
            after.list.body?.some?.((t) => t.title === 'Pack camera')
          ? 'After restart, Undo now brings Pack camera back.'
          : 'The client receives a different result.'
      : 'Replay incomplete.') +
    '</p>' +
    '<div class="flow">' +
    box('Before · ' + rev, html(outcome(key, before))) +
    iconArrow +
    box('After · saved copy', html(outcome(key, after))) +
    '</div>' +
    ruleText +
    '<details><summary>Replay evidence · complete responses</summary><pre>' +
    json({ before, after, reverted: rule?.reverted }) +
    '</pre></details></article>'
  );
}
function liveResults() {
  const v = latestView,
    current = replay?.version === v.version ? replay : undefined;
  const running = runningVersion === v.version;
  const inferred = v.predictions.map((p) => '<p><b>Inferred</b> · ' + html(p.text) + '</p>').join('');
  let evidence;
  if (current) {
    const keys = Object.keys(familyNames);
    const relevant = keys.filter(
      (k) => current.rules[k] || JSON.stringify(current.before[k]) !== JSON.stringify(current.after[k]),
    );
    if (!relevant.length) relevant.push('undo');
    const other = keys.filter((k) => !relevant.includes(k));
    evidence =
      relevant.map((k) => consequence(k, current)).join('') +
      (other.length
        ? '<details><summary>Other checked behaviors (' +
          other.length +
          ')</summary>' +
          other.map((k) => consequence(k, current)).join('') +
          '</details>'
        : '') +
      '<p class="note">Verification took ' +
      current.verificationMs +
      ' ms for both snapshots and rule replays.</p>';
  } else {
    evidence =
      inferred +
      '<p><b>' +
      (replayError?.version === v.version ? 'Unknown' : 'Pending') +
      '</b> · ' +
      html(
        replayError?.version === v.version
          ? replayError.text
          : running
            ? 'Replaying against isolated snapshots…'
            : 'Run the API checks to see what a client receives before and after.',
      ) +
      '</p>';
  }
  return (
    '<div id="live-results"><h2>User-visible consequences</h2>' +
    evidence +
    '<button class="pill" type="button" data-replay ' +
    (runningVersion ? 'disabled' : '') +
    '>' +
    (running ? 'Replaying…' : current ? 'Replay these checks again' : 'Replay before and after') +
    '</button>' +
    '<details><summary>Replay command and coverage</summary><pre>' +
    html(v.command) +
    '</pre><p>The Field Guide author wrote the restart check. The shared case authors supplied the list and health inputs and expected responses. The runner issues HTTP requests to fresh Node processes. UI behavior and other inputs remain unknown.</p></details></div>'
  );
}
const timings = [];
function timingRows() {
  return timings
    .slice(-12)
    .reverse()
    .map(
      (t) =>
        '<p><code>' +
        html(t.version.slice(0, 8)) +
        '</code> · save to visible ' +
        (t.visibleMs == null ? 'unknown' : t.visibleMs + ' ms') +
        ' · verification ' +
        (t.verifyMs == null ? 'pending' : t.verifyMs + ' ms') +
        '</p>',
    )
    .join('');
}
function drawLive(target, v, previous) {
  const n = v.changes.length;
  target.innerHTML =
    '<p class="eyebrow">Observed · pinned tree → working copy</p><h2>' +
    n +
    ' changed ' +
    (n === 1 ? 'file' : 'files') +
    '</h2><p>' +
    v.beforeCount +
    ' files before · ' +
    v.afterCount +
    ' after · ' +
    v.changes.filter((c) => c.outside).length +
    ' outside the focus on <code>' +
    html(v.focus) +
    '</code></p>' +
    (n ? '<p class="file">' + v.changes.map(c=>html(c.file) + ' (' + c.kind + (c.untracked ? ', untracked' : '') + ')').join(' · ') + '</p>' : '') +
    '<p class="note"><b>Agent-stated intent</b> · ' +
    html(v.intent || 'Unknown. No statement supplied.') +
    '</p>' +
    liveResults() +
    '<h2>File inventory</h2>' +
    (n ? v.changes.map((c) => fileDiff(c)).join('') : '<p>The files match the pinned tree.</p>') +
    '<details><summary>Complete before and after manifests · paths, modes, bytes and SHA-256</summary><pre>' +
    json(v.files) +
    '</pre></details>' +
    '<p class="note"><b>Unknown</b> · The inventory establishes which files changed. It cannot identify the author or explain the purpose of an unreported edit.</p>' +
    '<details><summary>Timing log · save to visible and verification</summary><div id="live-timing">' +
    timingRows() +
    '</div><p class="note">Foreground tab, same machine, last file modification to the next rendered frame. Target under 1 s. Initial loads, deletions, preserved timestamps and grouped saves have unknown save time. Verification measures the isolated replays.</p></details>' +
    '<p class="note">Edit <code>' +
    html(v.app) +
    '</code>. Baseline <code>' +
    rev +
    '</code> · snapshot <code>' +
    html(v.version.slice(0, 12)) +
    '</code>.</p>';
  target.dataset.version = v.version;
  if (v.receipt) {
    const event = timings.at(-1);
    if (event?.version === v.version) event.verifyMs = v.receipt.verificationMs;
  }
  if (previous?.version === v.version && target.dataset.visibleVersion === v.version) {
    target.querySelector('#live-timing').innerHTML = timingRows();
    return;
  }
  const prior = new Map((previous?.files || []).map((row) => [row.file, row.after]));
  const current = new Map(v.files.map((row) => [row.file, row.after]));
  const paths = [...new Set([...prior.keys(), ...current.keys()])];
  const changed = paths.filter(
    (path) => JSON.stringify(prior.get(path) || null) !== JSON.stringify(current.get(path) || null),
  );
  const path = changed.length === 1 ? changed[0] : null;
  const saved = previous && path && previous.mtimes[path] !== v.mtimes[path] ? v.mtimes[path] : null;
  const event = { version: v.version, verifyMs: v.receipt?.verificationMs };
  timings.push(event);
  if (timings.length > 12) timings.shift();
  // Two animation frames bracket a foreground rendering opportunity. Used by the timing pilot.
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      if (target.dataset.version === v.version) {
        target.dataset.visibleAt = String(Date.now());
        target.dataset.visibleVersion = v.version;
        if (saved && document.visibilityState === 'visible' && Date.now() >= saved)
          event.visibleMs = Number(target.dataset.visibleAt) - saved;
        target.querySelector('#live-timing').innerHTML = timingRows();
      }
    }),
  );
}
async function refreshEdits() {
  const target = document.getElementById('editor-output');
  if (!liveMode || !target || fetchingEdits) return;
  fetchingEdits = true;
  try {
    const response = await fetch('_edits.json', { cache: 'no-store' });
    if (!response.ok) throw new Error('Inventory unavailable (' + response.status + ')');
    const v = await response.json(),
      key = JSON.stringify(v);
    if (lastLiveKey === key && target.dataset.version === v.version) return;
    const previous = latestView;
    latestView = v;
    if (v.receipt) replay = v.receipt;
    lastLiveKey = key;
    drawLive(target, v, previous);
  } catch (error) {
    latestView = null;
    delete target.dataset.version;
    target.textContent = 'Unknown · ' + error.message + '. Retrying…';
  } finally {
    fetchingEdits = false;
  }
}
async function runLiveReplay() {
  const v = latestView;
  if (!v || runningVersion) return;
  runningVersion = v.version;
  replayError = null;
  const update = () => {
    const target = document.getElementById('live-results');
    if (target && latestView) target.outerHTML = liveResults();
  };
  update();
  try {
    const response = await fetch('_replay', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version: v.version }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || 'Replay unavailable');
    if (payload.version === v.version) replay = payload;
  } catch (error) {
    replayError = { version: v.version, text: error.message };
  } finally {
    runningVersion = null;
    await refreshEdits();
    update();
  }
}
