// Answer choices are shuffled for each run. The first is the reference answer.
export const projects = {
  flask: {name:'Flask notes', src:'timeline.json', steps:18},
  aigource: {name:'aigource', src:'timeline-aigource.json', steps:1270},
  aiblob: {name:'aiblob', src:'timeline-aiblob.json', steps:994}
}
export const questions = [
  ['flask','surface','Sanity','Which feature would you expect the generated Flask app to expose to a visitor?',
    ['Reading a note through a shared link','Reviewing an agent’s token budget','Playing back a Git timeline'],
    'notes.shared','notes.shared','The public share route renders the note and its owner.'],
  ['flask','wiring','Architecture','How do the API endpoints become part of the same application as the note pages?',
    ['The application factory registers the API blueprint','A second HTTP server proxies requests','The template loader discovers routes'],
    'app.<module>','app.create_app','The factory wires auth.bp, notes.bp and api.bp into one Flask app.'],
  ['flask','serialize','Implementation','When the JSON API serializes a shared note, what happens to its share token?',
    ['It is replaced by a boolean shared field','It is returned as the complete public URL','It is included as the share_token field'],
    'hub:models','models.Note.to_dict','The serializer pops share_token and sets shared according to whether the token exists.'],
  ['flask','rotation','Feature','A user regenerates their API credential. Which database change makes the old credential stop identifying them?',
    ['An update replaces users.api_token on the existing row','The app deletes all browser sessions','A per-token expiry timestamp is backdated'],
    'auth.token','models.regenerate_api_token','The existing user row receives the newly generated token. Subsequent token lookups match the stored value.'],
  ['flask','connection','Resource lifetime','Where is the request database connection taken from when teardown closes it?',
    ['It is popped from Flask g under db','It is dequeued from a process-wide connection pool','It is retrieved from the client session cookie'],
    'db.close_db','db.close_db','close_db pops db from g and closes the connection if present.'],
  ['flask','restart','Limitation','Two independent launches receive no SECRET_KEY setting or test override. What continuity problem can follow?',
    ['An existing signed session cookie may no longer validate','Saved note IDs start again at one','All public share tokens are regenerated'],
    'app.<module>','app.create_app','Each factory call uses a fresh random secret when the environment does not supply one. Session validation across launches is therefore not guaranteed.'],
  ['aigource','purpose','Sanity','What kind of activity does this tool visualize?',
    ['Coding agents working on repository files','Database transactions for a notes service','Raster changes between screenshots'],
    'src.main.dump','src.main.dump','The ingest queue supplies transcript events for replay or event-stream output.'],
  ['aigource','batch','Architecture','In dump mode, where are newly ingested events sorted before they reach stdout?',
    ['In each batch drained from the event queue','In a single sort after the entire follow period','In the output JSON reader'],
    'src.main.dump','src.main.dump','The loop polls ingest, drains the queue, qsorts that batch with ev_cmp and then prints its events.'],
  ['aigource','color','Implementation','Why can two different AI turns receive the same blame color?',
    ['A hash of the turn key is reduced modulo a fixed palette size','Color is determined only by file extension','Every change by the same PID shares a color'],
    'hub:src.metrics','src.metrics.st_blame_slot','The UTF-8-fixed turn key is hashed using FNV-1a and reduced modulo ST_BLAME_COLORS. A color alone cannot identify a turn.'],
  ['aigource','idle','Resource lifetime','A quiet client keeps its socket connected to the blame server. What idle time does the server report?',
    ['Zero while a client is connected','Time since the last request','Time since the last file change'],
    'src.serve.serve_run','src.serve.srv_idle','srv_idle returns zero when nc is nonzero. Otherwise it subtracts idle_since from the monotonic clock.'],
  ['aigource','comment','Feature','A blame comment starts with a fenced code sample followed by a prose line. Which part can become the short said field?',
    ['The first eligible prose line outside the fence','The opening code-fence marker','The entire sample and all following prose'],
    'hub:src.serve>src.serve.srv_poll','src.serve.j_said','j_said tracks fences, skips markup-only rules, and takes the first readable line.'],
  ['aigource','scope','Limitation','The parser infers that a command wrote to a file, but the changed lines are unknown. How is that guess represented in the event stream?',
    ['A touch event with an unknown line count','A normal edit with a reconstructed patch','A creation event with zero added lines'],
    'hub:src.transcript>src.transcript.tr_feed','src.transcript.emit_guesses','For a non-read, non-delete guess the emitter uses EV_TOUCH with a line count of −1. This distinguishes an inferred touch from a measured diff.'],
  ['aiblob','purpose','Sanity','What does moving the replay timeline let you inspect?',
    ['The application structure after a recorded edit','GPU memory at each video frame','The next suggested user prompt'],
    'hub:timeline','timeline.expand','The replay expands steps into successive states of blobs, edges and areas.'],
  ['aiblob','compat','Architecture','A legacy timeline dictionary has no schema number. How does the expander interpret its steps?',
    ['As full states','As incremental function patches','As a stream requiring a live writer'],
    'hub:timeline','timeline.expand','The missing schema defaults to 2. The old-format branch treats each step as a full state.'],
  ['aiblob','rename','Implementation','How can the diff reader recognize a whole-file rename when the new path has no previous hash and no seed?',
    ['Find a vanished path whose old content hash equals the new hash','Compare filename edit distance','Look for a matching function count in the same area'],
    'orphan:diffs','diffs.Reader._file','The reader searches the previous path map for the same hash at a path missing from the new map.'],
  ['aiblob','binary','Limitation','A binary asset changes but its file delta says +0/−0. What does the delta preserve?',
    ['Its changed state while omitting line counts','A claim that the bytes are identical','An exact count of moved image pixels'],
    'hub:timeline','timeline._file_delta','Binary content bypasses line differencing. State is determined separately.'],
  ['aiblob','identity','Storage detail','What does h10 use as the compact identifier of a stored text body?',
    ['The first ten hex characters of SHA-1','A ten-byte prefix of SHA-256','A monotonically increasing file number'],
    'orphan:diffs','diffs.h10','h10 hashes UTF-8 text with surrogatepass and truncates the hexadecimal SHA-1 digest to ten characters.'],
  ['aiblob','deletion','Replay detail','While reconstructing the file map at a historical step, what does a null file hash do?',
    ['Remove that path from the reconstructed map','Keep its previous hash','Record an empty text file'],
    'orphan:diffs','diffs.Reader.fmap','fmap folds file deltas up to the requested step. A null value pops the path.']
].map(([project,id,kind,prompt,choices,blob,symbol,explanation])=>({
  project,id:project+'-'+id,kind,prompt,choices,blob,symbol,explanation
}))

// Only one connection variant appears in a run. The second task uses a different
// recording and starts from the turn overview, so the entry path is also tested.
export const reviewQuestions = ['reuse', 'overwrite'].map((variant,i) => {
  const answers = ['The first connection is closed','The first connection is still usable','The first call returned no connection'];
  return {
    project:'pair', id:'pair-'+variant, kind:'Predict teardown',
    prompt:'A caller keeps the first connection, calls get_db again, then leaves the app context. Can the caller still use the first connection?',
    choices:i ? [answers[1],answers[0],answers[2]] : answers, blob:'db.close_db',symbol:'db.close_db',
    explanation:i ? 'The second call replaces g.db. Teardown pops and closes the second connection. The caller still holds the first.' :
      'The second call reuses the first connection. Teardown pops and closes that same connection.',
    start:{step:i,review:'1',resource:'ctx:g.db'}
  }
}).concat([{
  project:'aiblob',id:'review-carry',kind:'Trace a stored version',
  prompt:'At step 122, can the historical comparison still use the earlier version of demo/perf/b-harness-seeded.csv? Pin what supports your answer.',
  choices:['Yes. Its earlier version ID is carried forward.','No. The step explicitly removes this path.','Yes. The step replaces it with a new version ID.'],
  blob:'file:demo/perf/b-harness-seeded.csv', symbol:'stored file version', start:{step:121,review:'1'},
  evidence:{fileHistory:'1',path:'demo/perf/b-harness-seeded.csv'},
  explanation:'At step 122 the stored edit omits this path. Its before and after IDs match. At step 123 a recorded null removes it.'
}]);
