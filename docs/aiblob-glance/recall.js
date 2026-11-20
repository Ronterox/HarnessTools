// Curated paths from the final Flask demo. Each path has two code-backed edges.
const nodes = {
  guest:['♙','Visitor'], token:['⚿','Note’s share token'], note:['▤','Shared note'],
  owner:['♟','Note owner'], stored:['▤','Saved note'], missing:['⊘','404 on old link'],
  browser:['▣','Browser session'], userId:['#','User ID'], user:['♙','User account'],
  client:['⇄','API client'], apiKey:['⚿','User’s API token'], web:['▣','Web note list'],
  list:['≡','List query'], order:['↓','Last edit, then ID'],
  attempt:['↻','Failed sign-ins'], name:['@','Username'], limit:['◷','10-minute window'],
  edit:['✎','Edit request'], owns:['≟','Owner ID check'], denied:['⊘','403 on mismatch'],
  accountField:['#','Owner’s user ID'], signedOut:['○','Signed out'], apiError:['⚠','API error'], path:['⑂','/api/ path'], json:['{}','JSON error']
}
const paths = [
  {id:'share', area:'Note', title:'Visitor access', words:'guest anonymous visitor public open read shared sharing link someone recipient note', nodes:['guest','token','note'], verbs:['presents','looks up'],
   summary:"A visitor can open one note using its public link.",
   refs:[['notes.py','notes.shared','@bp.route("/share/<token>")'],['models.py','models.get_note_by_share_token','SELECT * FROM notes WHERE share_token = ?']],
   question:'Someone opens a shared note without signing in. What connects their URL to that particular note?', options:['The note’s share token','A session user ID','An API token']},
  {id:'unshare', area:'Note', title:'Withdraw sharing', words:'owner revoke disable unshare stop old public link sharing note remove access', nodes:['owner','token','missing'], verbs:['clears','old link yields'],
   summary:"The owner revokes public access by clearing the token saved on the note.",
   refs:[['notes.py','notes.unshare','note.share_token = None'],['notes.py','notes.shared','if note is None:\n    abort(404)']],
   question:'After an owner unshares a note, where does the old public link lead?', options:['404 on the old link','The sign-in form','The owner’s private edit page']},
  {id:'publish', area:'Note', title:'Issue a share link', words:'owner issue create publish generate existing reuse share link save note persist', nodes:['owner','token','stored'], verbs:['issues if absent','saved with'],
   summary:"The owner can issue a public read-only link for a note.",
   refs:[['notes.py','notes.share','if note.share_token is None:\n    note.share_token = models.new_token()'],['models.py','models.save_note','UPDATE notes SET title = ?, body = ?, share_token = ?, updated_at = ?']],
   question:'An owner presses Share twice on the same note. When is a fresh link token issued?', options:['Only when the note has no token','Every time Share is pressed','When a visitor opens the link']},
  {id:'session', area:'User', title:'Session identity', words:'browser cookie session remember sign logged identity account who user signed in', nodes:['browser','userId','user'], verbs:['stores','loads'],
   summary:"The app uses the ID in the session to load the signed-in user.",
   refs:[['auth.py','auth.login','session["user_id"] = user.id'],['auth.py','auth.load_logged_in_user','g.user = models.get_user(user_id) if user_id is not None else None']],
   question:'What does the browser session carry into the next request to identify the signed-in user?', options:['A user ID','A password hash','A note ID']},
  {id:'api', area:'Database', title:'API identity', words:'client api request header bearer token machine script program authentication account', nodes:['client','apiKey','user'], verbs:['sends','identifies'],
   summary:"The app uses a credential from the request header to find the account making the API call.",
   refs:[['api.py','api._token_from_request','return request.headers.get("X-API-Token", "").strip() or None'],['models.py','models.get_user_by_token','SELECT * FROM users WHERE api_token = ?']],
   question:'An API client presents its token. Which record does the token lookup resolve?', options:['A user','A shared note','A browser session']},
  {id:'sort', area:'Note', title:'List ordering', words:'list sort order latest recent updated tie timestamp notes web page sequence', nodes:['web','list','order'], verbs:['calls','sorts by'],
   summary:"The owner’s notes are ordered by last edit, then by note ID, both descending.",
   refs:[['notes.py','notes.index','notes=models.list_notes(g.user.id)'],['models.py','models.list_notes','ORDER BY updated_at DESC, id DESC']],
   question:'Two notes have exactly the same update time. Which field breaks the tie?', options:['Note ID','Title','Creation time']},
  {id:'limit', area:'User', title:'Login attempts', words:'failed login sign in attempts throttle retry window lock rate limit repeated password username', nodes:['attempt','name','limit'], verbs:['grouped by','counted over'],
   summary:"The app counts recent failed sign-ins for each username before allowing another login.",
   refs:[['auth.py','auth.record_failure','INSERT INTO login_attempts (username, attempted_at) VALUES (?, ?)'],['auth.py','auth.recent_failures','WHERE username = ? AND attempted_at > ?']],
   question:'Which identity groups failed attempts inside the login time window?', options:['Username','Browser session','Client IP']},
  {id:'edit', area:'Note', title:'Edit permission', words:'edit change write modify someone else ownership permission wrong forbidden different note owner', nodes:['edit','owns','denied'], verbs:['requires','rejects'],
   summary:"Only the owner of a private note can open its edit route.",
   refs:[['notes.py','notes.edit','note = get_owned_note(note_id)'],['notes.py','notes.get_owned_note','if note.user_id != g.user.id:\n    abort(403)']],
   question:'A signed-in user opens another owner’s private edit route. What decides whether the request is denied?', options:['The note owner ID compared with the signed-in ID','The presence of a share link','The age of the note']},
  {id:'ownership', area:'Database', title:'Stored ownership', words:'database stored data belongs person saved owner account relationship foreign key', nodes:['stored','accountField','user'], verbs:['stores','points to'],
   summary:"Each note stores its owner’s user ID as a foreign key to the users table.",
   refs:[['db.py','db.SCHEMA','user_id     INTEGER NOT NULL REFERENCES users(id)'],['models.py','models.get_user','SELECT * FROM users WHERE id = ?']],
   question:'In the database, what connects a saved note to the person who owns it?', options:['The owner’s user ID','The note title','The public link']},
  {id:'logout', area:'User', title:'Sign out', words:'user leaves logout signing out log off end browser forget session account', nodes:['user','browser','signedOut'], verbs:['signs out of','is cleared'],
   summary:"Signing out clears the current browser session.",
   refs:[['auth.py','auth.logout','@bp.route("/logout", methods=("POST",))'],['auth.py','auth.logout','session.clear()']],
   question:'A user signs out. What does the app clear so the browser forgets who they are?', options:['The browser session','The user’s saved notes','The account’s API key']},
  {id:'error', area:'Database', title:'Error format', words:'api fails error response json html format accept request path route client rendering', nodes:['apiError','path','json'], verbs:['checks','selects'],
   summary:"A handled error on an API route is returned to the client as JSON.",
   refs:[['errors.py','errors.wants_json','if request.path.startswith("/api/"):\n    return True'],['errors.py','errors.render_error','response = jsonify(error=name, message=description, status=code)']],
   question:'An API request asks for HTML and hits a handled error. What gives JSON priority?', options:['The request path starts with /api/','The account owns a note','The language of the browser']}
]
const blobIds = {share:'notes.shared',unshare:'notes.unshare',publish:'notes.share',edit:'notes.edit',
  ownership:'hub:models',logout:'auth.logout',session:'auth.load_logged_in_user',api:'api.create_note',sort:'notes.index',limit:'auth.login',error:'errors.render_error'}
// Business vocabulary is editorial. The displayed identifiers and table columns come from the fixture.
const concepts = [
  {name:'Identity', aliases:'identity identities identify account person who belongs', notes:{
    session:"The session identifies the person currently signed in to this browser.",
    api:"The token identifies the account a client is acting for.",
    limit:"The username entered on a failed attempt identifies whose attempts count together, even before sign-in succeeds.",
    ownership:"The owner ID on a note identifies the account it belongs to.",
  }, meaning:'Which person this action belongs to. A browser session, a connected program and a failed sign-in each use a different clue.', evidence:'auth.load_logged_in_user · models.get_user_by_token · auth.recent_failures'},
  {name:'Time window', aliases:'window period minutes recent cutoff time span rolling', notes:{
    limit:"Only failed attempts within the last ten minutes count toward the login limit.",
  }, meaning:'The stretch of recent time counted together. Older sign-in attempts drop out of the count.', evidence:'auth.recent_failures · LOGIN_WINDOW_SECONDS'},
  {name:'Record', aliases:'record records row stored entry database', notes:{
    ownership:"Each saved note has a row in notes that points to its owner’s row in users.",
    api:"The matching record is a row in users for the account that issued the token.",
    share:"The matching record is the saved note whose share token appears in the public link.",
  }, meaning:'One saved entry, such as one account in users or one note in notes.', evidence:'db.SCHEMA'},
  {name:'Lookup', aliases:'lookup look up resolve resolves resolution match matches find fetch', notes:{
    api:"The app matches the client’s token against users.api_token to find the account behind the request.",
    share:"Opening the link looks up a note by its share token so a visitor can read it.",
    session:"On each request the app looks up the session’s user ID to load the signed-in account.",
  }, meaning:'Use a value you already have to find the saved entry it belongs to. Which entry depends on which kind of key you have.', evidence:'models.get_user_by_token · models.get_note_by_share_token'},
  {name:'Access key', aliases:'token tokens access key credential bearer secret', notes:{
    api:"An API token lets a connected program make requests on behalf of one account.",
    share:"The token in a public link lets its holder read one shared note.",
    unshare:"Clearing the note’s share token makes its old public link stop working.",
    publish:"Sharing issues a token for this note and reuses it while the link is active.",
  }, meaning:'A value another party can present. A public note link and a connected program use different kinds of keys in this app.', evidence:'notes.share_token · users.api_token'},
  {name:'Tied times', aliases:'tie ties tied equal same identical timestamp order', notes:{
    sort:"When notes have the same edit time, the larger note ID appears first.",
  }, meaning:'Two notes can have an identical edit time. A second ordering field decides their positions.', evidence:'models.list_notes · notes.updated_at'},
  {name:'Reuse a link', aliases:'reuse same existing twice identical link', notes:{
    publish:"Pressing Share again gives the owner the same link while its token is active.",
  }, meaning:'Sharing a note again can point to the same public link.', evidence:'notes.share'},
  {name:'Sign-in session', aliases:'session cookie browser remembers logged login user', notes:{
    session:"The browser session carries the user ID between visits so the app remembers who signed in.",
    logout:"Signing out clears the session that let this browser act as the user.",
  }, meaning:'The browser carries sign-in information between visits. Signing out clears that information.', evidence:'auth.login · auth.logout'}
]
const facets = {
  'Notes & sharing':['share','unshare','publish','sort','edit','ownership'],
  'People & sign-in':['session','logout','limit','ownership','api','edit'],
  'Connected apps':['api','error'],
  'Stored data':['ownership','sort','limit','share','api']
}
const stages = [10,7,5,3,2]
const reportKey = 'aiblob.recall.lastRun.v2'
const storageKey = 'aiblob.recall.seen.v1'
let seen
try { seen = new Set(JSON.parse(localStorage.getItem(storageKey) || '[]')) } catch { seen = new Set() }
function remember(id) {
  seen.add(id)
  try { localStorage.setItem(storageKey,JSON.stringify([...seen])) } catch { /* In-memory history still applies. */ }
}
const el = Object.fromEntries([...document.querySelectorAll('[id]')].map(e => [e.id,e]))
function element(tag, text) {
  const item = document.createElement(tag)
  item.textContent = text
  return item
}
function button(parent, label, action, style='') {
  const b = element('button',label)
  b.className = style
  b.onclick = action
  parent.append(b)
  return b
}
function shuffled(items) {
  const copy = [...items]
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[copy[i],copy[j]] = [copy[j],copy[i]]
  }
  return copy
}
let mode, target, selected, area, stage, clock, frame, lookupStart, shownAt, exposure, valid, picks
let deck = [], results = []
function screen(label, title, hint='') {
  clearTimeout(clock)
  cancelAnimationFrame(frame)
  el.status.textContent = label
  el.title.textContent = title
  el.hint.textContent = hint
  el.graph.hidden = el.finder.hidden = true
  for (const k of ['answers','actions','report','proof','related']) el[k].replaceChildren()
}
function home() {
  mode = 'home'
  screen('Flask demo · code relationships','Find a relationship from memory','Start with a question. Find a path by typing what you remember or choosing an area. The first path stays visible for 10 seconds.')
  const available = paths.filter(p => !seen.has(p.id)).length
  if (available) button(el.actions,'Start trial',() => {
    stage = 0
    deck = shuffled(paths.filter(p => !seen.has(p.id)))
    results = []
    next()
  },'primary')
  button(el.actions,'Explore freely',explore)
  try {
    const saved = JSON.parse(localStorage.getItem(reportKey) || 'null')
    if (saved?.length) button(el.actions,'Review last saved run',()=>{results = saved; finish()})
  } catch {}
  el.report.append(element('p',available + ' unseen questions on this browser.'))
  if (available < paths.length) button(el.report,'Reset seen history for a new viewer',() => {
    seen.clear()
    try { localStorage.removeItem(storageKey) } catch {}
    home()
  })
}
function next() {
  target = deck.find(p => !seen.has(p.id))
  if (!target || stage >= stages.length) { finish(); return }
  remember(target.id)
  mode = 'lookup'
  screen('Question ' + (results.length+1) + ' · ' + stages[stage] + '-second view',target.question,'Choose the connection you would inspect. Viewing time starts when the path opens.')
  openFinder()
  lookupStart = performance.now()
  hiddenMs = 0
  hiddenSince = document.hidden ? lookupStart : null
}
function explore() {
  mode = 'explore'
  screen('Explore · untimed','What do you remember?','Try “visitor note” or choose an area. Select an arrow for its code evidence. Opening a path takes it out of the unseen trial pool.')
  openFinder()
}
function openFinder() {
  el.finder.hidden = false
  el.search.value = ''
  area = ''
  picks = []
  el.areas.replaceChildren()
  for (const a of Object.keys(facets)) {
    const b = button(el.areas,a,() => {
      flushQuery()
      area = area === a ? '' : a
      matches()
      logAction('area')
    })
    b.dataset.area = a
    const glyph = element('i',{'Notes & sharing':'▤','People & sign-in':'♙','Connected apps':'⇄','Stored data':'▥'}[a])
    glyph.setAttribute('aria-hidden','true')
    b.prepend(glyph)
  }
  matches()
  button(el.actions,mode === 'lookup' ? 'Finish trial' : 'Home',mode === 'lookup' ? finish : home)
  el.search.focus()
}
const stop = new Set('a an and the of to how what for in with is it its'.split(' '))
function terms(text) {
  return [...new Set((text.toLowerCase().match(/[a-z0-9]+/g)||[]).filter(w=>!stop.has(w))
    .map(w => w.length>3 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0,-1) : w))]
}
function sourceTerms(p) {
  const symbols = p.refs.map(([,symbol])=>symbol)
  if (p.id === 'unshare') symbols.push('models.save_note','models.get_note_by_share_token')
  const ids = new Set(symbols.flatMap(symbol=>[symbol,...(recallIndex.symbols[symbol] || [])]))
  if (p.id === 'ownership') {
    for (const [field, target] of Object.entries(recallIndex.foreignKeys)) ids.add(field).add(target)
  }
  return [...ids]
}
const index = paths.map(p => ({p, identifiers:sourceTerms(p),
  local:terms([p.words,p.title,p.area,...p.nodes.map(n=>nodes[n][1]),...p.verbs].join(' ')),
  concepts:concepts.filter(c => Object.hasOwn(c.notes,p.id))}))
let visibleMatches = [], queryTimer, hiddenMs=0, hiddenSince=null
function logAction(kind) {
  if (mode !== 'lookup') return
  const event = {kind, ms:Math.round(performance.now()-lookupStart), query:el.search.value, area,
    matches:visibleMatches.slice()}
  const last = picks.at(-1)
  if (last?.kind === kind && last.query === event.query && last.area === area) return
  picks.push(event)
}
function flushQuery() {
  if (queryTimer !== undefined) {
    clearTimeout(queryTimer)
    queryTimer = undefined
    logAction('query')
  }
}
function matches() {
  const query = el.search.value.trim().toLowerCase()
  const words = terms(query)
  const exactIdentifier = /^[a-z_]+[.][a-z_]+$/.test(query) || query.includes('_')
  const ranked = index.map(({p,local,identifiers,concepts:domain}) => {
    const code = terms(identifiers.join(' '))
    const labels = domain.map(concept => ({
      concept, hits:words.filter(w=>terms(concept.aliases).includes(w))
    })).filter(label=>label.hits.length)
    labels.sort((a,b)=>b.hits.length-a.hits.length ||
      Number(terms(b.concept.name).some(w=>words.includes(w))) -
      Number(terms(a.concept.name).some(w=>words.includes(w))))
    const exact = query && identifiers.find(i=>i.toLowerCase() === query)
    const score = words.reduce((n,w)=>n + (local.includes(w)?4:0) + (code.includes(w)?2:0) +
      (labels.some(label=>label.hits.includes(w))?3:0),0) + (exact?30:0)
    const label = labels[0]
    const codeHit = identifiers.find(i=>words.some(w=>terms(i).includes(w)))
    const lexicalHits = words.filter(w=>local.includes(w) || code.includes(w))
    const hits = label?.hits || lexicalHits
    const cue = exactIdentifier ? exact : (el.search.value.match(/[a-z0-9]+/gi)||[])
      .filter(word=>hits.includes(terms(word)[0])).join(' ')
    let comment = p.summary
    if (label && !exactIdentifier) comment = label.concept.notes[p.id]
    else if (codeHit && !words.some(w=>local.includes(w)) && !exactIdentifier)
      comment = `Matched ${codeHit}. ${p.summary}`
    return {p,score,exact,cue,comment}
  }).filter(x=>{
    if (exactIdentifier) return x.exact
    return words.length ? x.score>0 : area && facets[area].includes(x.p.id)
  })
  const within = p=> !area || facets[area].includes(p.id)
  ranked.sort((a,b)=>Number(within(b.p))-Number(within(a.p)) || b.score-a.score)
  visibleMatches = ranked.map(x=>x.p.id)
  el.matches.replaceChildren()
  for (const {p,cue,comment} of ranked) {
    const b = button(el.matches,p.title,()=>showPath(p),'pick')
    b.append(element('span',[p.area,!within(p) && 'outside selected group'].filter(Boolean).join(' · ')))
    const line = element('span','')
    line.className = 'match-note'
    if (cue) line.append(element('strong',cue), ' — ')
    line.append(comment)
    b.append(line)
  }
  if (words.length && !ranked.length) el.matches.append(element('p','No matching path. Try a domain term or clear the search.'))
  el.fields.replaceChildren()
  const fields = Object.entries(recallIndex.tables).flatMap(([table,cols])=>cols.map(col=>table+'.'+col))
  const matchedFields = fields.filter(f=>words.length && (f===query || words.every(w=>terms(f).includes(w))))
  if (matchedFields.length) {
    const box = element('details','')
    box.append(element('summary','Database fields · '+matchedFields.length))
    for (const f of matchedFields) {
      const line = element('p','')
      const dest = recallIndex.foreignKeys[f]
      const b = button(line,f,()=>{ flushQuery(); el.search.value = f; matches(); logAction('inspect field') })
      b.title = 'Find paths using '+f
      if (dest) line.append(' → '+dest)
      box.append(line)
    }
    box.ontoggle = () => { if (box.open) logAction('show fields') }
    el.fields.append(box)
  }
  for (const b of el.areas.children) b.setAttribute('aria-pressed',String(area === b.dataset.area))
  updateTermHints(query,words)
}
function updateTermHints(query,words) {
  el.termHelp.replaceChildren()
  el.termHint.hidden = true
  const promptWords = mode === 'lookup' ? terms(target.question) : []
  const relevant = concepts.filter(c=>{
    if (!query) return terms(c.name).every(w=>promptWords.includes(w))
    return words.some(w=>terms(c.name+' '+c.aliases).includes(w))
  })
  el.termHelp.hidden = relevant.length === 0
  for (const c of relevant.slice(0,2)) {
    const toggle = button(el.termHelp,c.name+'?',()=>{
      const open = toggle.getAttribute('aria-expanded') !== 'true'
      for (const other of el.termHelp.children) other.setAttribute('aria-expanded','false')
      toggle.setAttribute('aria-expanded',String(open))
      el.termHint.textContent = c.meaning.split('. ')[0].replace(/[.]?$/,'.')
      el.termHint.hidden = !open
      if (open) logAction('term hint · '+c.name)
    })
    toggle.setAttribute('aria-controls','termHint')
    toggle.setAttribute('aria-expanded','false')
  }
}
el.search.oninput = () => {
  matches()
  clearTimeout(queryTimer)
  queryTimer = setTimeout(flushQuery,350)
}
el.search.onkeydown = e => {
  if (e.key === 'Enter') {
    e.preventDefault()
    el.matches.querySelector('button')?.click()
  }
}
function evidence(index) {
  const [file,symbol,snippet] = selected.refs[index]
  el.proof.replaceChildren(element('h2',symbol),element('pre',snippet))
  const link = element('a','Open '+file)
  link.href = '../../aiblob/demo/app/'+file
  el.proof.append(link)
  if (selected.id === 'share' && index === 0) {
    el.proof.append(element('p','Visitor is a role inferred from the public route. The sharing test opens this link after logging out.'))
    const test = element('a','test_share_link_is_read_only_and_revocable')
    test.href = '../../aiblob/demo/app/tests/test_app.py'
    el.proof.append(test)
  }
}
let lookupMs, navigation
function showPath(p) {
  selected = p
  const timed = mode === 'lookup'
  if (timed) {
    flushQuery()
    lookupMs = Math.round(performance.now()-lookupStart)
    navigation = {query:el.search.value, area, actions:[...picks], visible_lookup_ms:Math.max(0,lookupMs-Math.round(hiddenMs))}
    mode = 'view'
    shownAt = performance.now()
  }
  remember(p.id)
  screen(timed ? 'Read the path · '+stages[stage]+' seconds' : 'Explore · code path',timed ? target.question : p.title)
  el.graph.hidden = false
  el.crumb.replaceChildren()
  for (const a of ['Note','User','Database']) {
    const marker = element('span',a)
    marker.className = a === p.area ? 'landmark active' : 'landmark'
    el.crumb.append(marker)
  }
  el.crumb.append(element('strong',p.title))
  el.flow.classList.toggle('branched',p.id === 'limit')
  el.flow.replaceChildren()
  p.nodes.forEach((n,i) => {
    const node = element(timed ? 'div' : 'button','')
    if (!timed) {
      node.setAttribute('aria-label',nodes[n][1]+' · find connected paths')
      node.onclick = () => connections(p,n)
    }
    node.className = 'node'
    const icon = element('span',nodes[n][0])
    icon.className = 'icon'
    icon.setAttribute('aria-hidden','true')
    node.append(icon,element('span',nodes[n][1]))
    el.flow.append(node)
    if (i===2) return
    const edge = element(timed ? 'div':'button','')
    edge.className = 'edge'
    edge.append(element('span',p.verbs[i]))
    if (!timed) {
      edge.setAttribute('aria-label',p.verbs[i]+' · show code evidence')
      edge.onclick = () => evidence(i)
    }
    el.flow.append(edge)
  })
  if (timed) {
    frame = requestAnimationFrame(() => {
      shownAt = performance.now()
      if (document.hidden) { mask(true); return }
      clock = setTimeout(mask,stages[stage]*1000)
    })
  } else {
    connections(p,p.nodes[1])
    const mapLink = element('a','Open blob on local map')
    const areaId = {Database:'a1',Note:'a2',User:'a4'}[p.area]
    mapLink.href = 'http://127.0.0.1:8798/index.html?step=17&areas=1&area='+areaId+'&drill='+encodeURIComponent(blobIds[p.id])
    el.actions.append(mapLink)
    button(el.actions,'Find another connection',explore)
    button(el.actions,'Home',home)
  }
}
function connections(p,id) {
  el.related.replaceChildren(element('strong',nodes[id][1]))
  const neighbours = paths.filter(q=>q !== p && q.nodes.includes(id))
  for (const q of neighbours) button(el.related,'↗ '+q.title,()=>showPath(q))
  if (!neighbours.length) el.related.append(element('span','No other indexed path.'))
  const bookmark = element('a','Link to this connection')
  const url = new URL(location.href)
  url.search = new URLSearchParams({path:p.id,node:id})
  bookmark.href = url.href
  el.related.append(bookmark)
}
function mask(interrupted=false) {
  if (mode !== 'view') return
  mode = 'answer'
  exposure = Math.round(performance.now()-shownAt)
  valid = !interrupted && Math.abs(exposure-stages[stage]*1000)<=150
  screen('Answer from memory',target.question)
  for (const answer of [...shuffled(target.options),'Could not tell']) {
    button(el.answers,answer,()=>record(answer),'choice')
  }
}
document.addEventListener('visibilitychange',() => {
  if (mode === 'lookup') {
    if (document.hidden) hiddenSince = performance.now()
    else if (hiddenSince !== null) { hiddenMs += performance.now()-hiddenSince; hiddenSince = null }
  }
  if (document.hidden && mode === 'view') mask(true)
})
function record(answer) {
  const found = selected===target
  const correct = answer===target.options[0]
  results.push({question:target.id,prompt:target.question,expected:target.options[0],selected:selected.id,found,answer,correct,valid,
    seconds:stages[stage],lookup_ms:lookupMs,view_ms:exposure,...navigation})
  try { localStorage.setItem(reportKey,JSON.stringify(results)) } catch {}
  const advance = valid && correct && found
  if (advance) stage++
  mode = 'between'
  screen('Result',!valid?'Exposure interrupted':!found?'A different path was selected':correct?'Connection found':'Path found · answer missed',
    advance && stage<stages.length ? 'Next question · '+stages[stage]+' seconds.' : '')
  if (stage<stages.length && deck.some(p=>!seen.has(p.id))) button(el.actions,'Next unseen question',next,'primary')
  button(el.actions,'Finish and review',finish)
}
function finish() {
  mode = 'finished'
  const pass = results.filter(r=>r.valid && r.found && r.correct)
  flushQuery()
  screen('Trial results',pass.length+(pass.length===1?' path':' paths')+' found and understood',
    'Each row records lookup time, first selection and the answer after the path disappeared.')
  for (const r of results) {
    const p = paths.find(p=>p.id===r.question)
    const d = element('details','')
    d.append(element('summary',p.title+' · '+r.seconds+' s · '+(!r.valid?'excluded':!r.found?'different path':r.correct?'correct':'missed')),
      element('p',r.prompt || p.question),element('p','Your answer · '+r.answer),element('p','Code-backed answer · '+(r.expected || p.options[0])))
    el.report.append(d)
  }
  const raw = element('details','')
  raw.append(element('summary','Timing and navigation record'),element('pre',JSON.stringify(results,null,2)))
  el.report.append(raw)
  if (results.length) button(el.actions,'Download results',() => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(results,null,2)],{type:'application/json'}))
    const link = element('a','')
    link.href = url
    link.download = 'aiblob-recall-results.json'
    link.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  })
  button(el.actions,'Home',home)
}
const entry = new URLSearchParams(location.search)
const direct = paths.find(p=>p.id === entry.get('path'))
if (direct) {
  mode = 'explore'
  showPath(direct)
  if (direct.nodes.includes(entry.get('node'))) connections(direct,entry.get('node'))
} else {
  home()
}
