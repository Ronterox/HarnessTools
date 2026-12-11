import { projects as baselineProjects, questions, reviewQuestions } from './study-questions.js'

const $ = id => document.getElementById(id)
const projects = {...baselineProjects, pair:{name:'Connection comparison',src:'connection-pair.json',steps:2}}
const bank = new Map([...questions,...reviewQuestions].map(q => [q.id, q]))
const prefix = 'aiblob.study.v1.'
const frame = $('map')
const page = $('page')
const work = $('work')
const controls = $('controls')
let run, phase = 'home', visible = !document.hidden, tick = performance.now()
let verbose = false, syncing = false, queued = false, disk = '', localOK = true
let loaded = '', generation = 0, lastView = '', dwell = null, hoverSince = 0, reported = false
let inside = false, saveTimer, listeners
const q = () => bank.get(run.order[run.responses.length]?.id)
const current = () => run?.current
const iso = () => new Date().toISOString()
const secs = ms => (ms / 1000).toFixed(1) + ' s'

function el(tag, text, parent, props = {}) {
  const node = document.createElement(tag)
  if (text != null) node.textContent = text
  Object.assign(node, props)
  parent.append(node)
  return node
}
function button(label, parent, action, primary = false) {
  const b = el('button', label, parent, {type:'button', className:primary ? 'primary' : ''})
  b.onclick = action
  return b
}
function shuffle(items) {
  const list = [...items]
  for (let i = list.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[list[i], list[j]] = [list[j], list[i]]
  }
  return list
}
function clock() {
  const now = performance.now()
  if (visible && current() && (phase === 'map' || phase === 'answer')) {
    current()[phase + '_ms'] += Math.max(0, now - tick)
  }
  tick = now
}
function changePhase(next) {
  if (phase === 'map' && next !== 'map' && mapState()?.playing) {
    frame.contentDocument.getElementById('play').click()
  }
  clock()
  phase = next
  inside = false
  dwell = null
  frame.style.visibility = phase === 'map' || phase === 'loading' ? '' : 'hidden'
}
function storageLabel() {
  $('storage').textContent = [run && (localOK ? 'Saved in this browser' : 'Browser save failed · download your report'),
    verbose && (disk || 'Server recording enabled')].filter(Boolean).join(' · ')
}
function save() {
  clearTimeout(saveTimer)
  saveTimer = null
  if (!run) return
  clock()
  run.revision++
  try {
    localStorage.setItem(prefix + run.id, JSON.stringify(run))
    localOK = true
  } catch { localOK = false }
  storageLabel()
}
function scheduleSave() {
  if (!saveTimer) saveTimer = setTimeout(() => { saveTimer = null; save() }, 400)
}
async function sync() {
  if (!verbose || !run) return
  if (syncing) { queued = true; return }
  syncing = true
  const id = run.id
  try {
    const result = await fetch('/study/runs/' + id, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(run)
    })
    if (!result.ok) throw Error(result.status)
    if (run?.id === id) disk = 'Report saved on server'
  } catch {
    if (run?.id === id) disk = 'Server save failed · download available'
  } finally {
    syncing = false
    storageLabel()
    if (queued) { queued = false; save(); sync() }
  }
}
function checkpoint() { save(); sync() }
function event(type, data = {}) {
  const c = current()
  if (!c) return
  clock()
  if (c.events.length < 1500) c.events.push({at:iso(), map_ms:Math.round(c.map_ms), type, ...data})
  else c.omitted++
  scheduleSave()
}
function mapState() {
  try { return frame.contentWindow.aiblobStudyState?.() } catch { return null }
}
function traceView() {
  if (phase !== 'map' || !visible) return
  const state = mapState()
  if (!state) return
  const {hover, ...view} = state
  const serial = JSON.stringify(view)
  if (serial !== lastView) {
    lastView = serial
    current().last_view = view
    event('view', {view})
  }
  const target = inside ? hover : null
  if (target !== dwell) { dwell = target; hoverSince = performance.now(); reported = false }
  if (dwell && !reported && performance.now() - hoverSince >= 600) {
    reported = true
    event('pointer_dwell', {target:dwell, step:view.step, blob:view.blob})
  }
}
function attachMap() {
  listeners?.abort()
  listeners = new AbortController()
  const doc = frame.contentDocument
  const opts = {capture:true, signal:listeners.signal}
  const active = () => phase === 'map' && visible
  inside = false
  doc.addEventListener('pointermove', e => { inside = e.target.id === 'map' }, opts)
  doc.documentElement.addEventListener('pointerleave', () => { inside = false; dwell = null }, {signal:listeners.signal})
  doc.addEventListener('click', e => {
    if (!active()) return
    const t = e.target.closest?.('button, input, select, a, canvas, [role=button]') || e.target
    const state = mapState()
    if (!e.isTrusted && t.id === 'play') return
    event('click', {control:t.id || t.title || t.textContent?.trim().slice(0,80) || t.tagName,
      x:Math.round(e.clientX), y:Math.round(e.clientY), width:doc.documentElement.clientWidth,
      height:doc.documentElement.clientHeight, target:t.id === 'map' ? state?.hover : null, step:state?.step})
    setTimeout(traceView, 0)
  }, opts)
  let wheelAt = -Infinity
  doc.addEventListener('wheel', e => {
    if (active() && performance.now() - wheelAt > 350) {
      wheelAt = performance.now()
      event('wheel', {control:e.target.id, direction:Math.sign(e.deltaY), step:mapState()?.step})
    }
  }, {...opts, passive:true})
  let searchValue = ''
  const logSearch = (input) => {
    const value = input.value
    if (active() && value !== searchValue) { event('map_search', {value}); searchValue = value }
  }
  let searchTimer
  doc.addEventListener('input', e => {
    if (!['clq','reviewQuery'].includes(e.target.id) || !active()) return
    clearTimeout(searchTimer)
    searchTimer = setTimeout(() => logSearch(e.target), 300)
  }, opts)
  doc.addEventListener('focusout', e => { if (['clq','reviewQuery'].includes(e.target.id)) logSearch(e.target) }, opts)
  listeners.signal.addEventListener('abort', () => clearTimeout(searchTimer))
}
function showMain(title) {
  frame.contentWindow.aiblobStudySetVisible?.(false)
  work.hidden = true
  page.hidden = false
  page.replaceChildren()
  el('h1', title, page)
}
function home() {
  changePhase('home')
  run = null
  disk = ''
  storageLabel()
  showMain('Review a generated app')
  el('p','Explore the real map to answer questions about the code. Some answers can be inferred. Record how you reached each one. Your score and the source references appear when you finish.',page)
  el('p','The trial records visible exploration and answer time, map controls, search terms and sustained pointer hovers. You can pause, resume or finish early.',page)
  const row = el('div',null,page,{className:'row'})
  const select = el('select',null,row)
  select.setAttribute('aria-label','Map to review')
  for (const [value,label] of [['all','All three maps · 18 questions'],...Object.entries(baselineProjects).map(([k,p])=>[k,p.name+' · 6 questions']),['review','Review experiment · 2 predictions']]) el('option',label,select,{value})
  if (new URLSearchParams(location.search).get('experiment') === 'review') select.value = 'review'
  button('Start trial',row,()=>start(select.value),true)
  el('a','ImageBreaker · four editing tasks with a 50/50 comparison',page,{href:'edit-trial.html'})
  const saved = []
  try {
    for (const key of Object.keys(localStorage).filter(k=>k.startsWith(prefix))) {
      const r = JSON.parse(localStorage.getItem(key))
      if (r?.version === 1 && Array.isArray(r.order)) saved.push(r)
    }
  } catch { el('p','Browser storage unavailable. Download the report before closing this tab.',page) }
  if (saved.length) el('h2','Your runs',page)
  for (const r of saved.sort((a,b)=>b.started_at.localeCompare(a.started_at))) {
    const line = el('div',null,page,{className:'row'})
    el('span',new Date(r.started_at).toLocaleString()+' · '+r.responses.length+'/'+r.order.length,line)
    button(r.ended_at ? 'Review report' : 'Resume trial',line,()=>{
      run = r
      if (r.ended_at) finishPage()
      else if (current()) loadMap()
      else next()
    })
  }
}
function start(project) {
  const items = project === 'review'
    ? [shuffle(reviewQuestions.filter(q=>q.project==='pair'))[0], reviewQuestions.find(q=>q.id==='review-carry')]
    : (project === 'all' ? Object.keys(baselineProjects) : [project]).flatMap(k=>shuffle(questions.filter(item=>item.project===k)))
  const order = items.map(item=>({id:item.id, choices:shuffle(item.choices)}))
  run = {version:1, id:crypto.randomUUID(), revision:0, started_at:iso(), ended_at:null,
    scope:project, order, responses:[], current:null}
  next()
}
function next() {
  if (!q()) return finish()
  const item = q()
  run.current = {id:item.id, project:item.project, kind:item.kind, prompt:item.prompt, source:projects[item.project].src, presented_at:null, map_ms:0, answer_ms:0, choice:null, basis:'',
    note:'', pins:[], events:[], omitted:0, last_view:null}
  loadMap()
}
function panel() {
  page.hidden = true
  work.hidden = false
  frame.contentWindow.aiblobStudySetVisible?.(true)
  $('where').textContent = projects[q().project].name+' · Question '+(run.responses.length+1)+' of '+run.order.length
  controls.replaceChildren()
}
function mapURL(item, view) {
  const p = projects[item.project]
  const params = new URLSearchParams({study:'1',src:p.src,areas:view?.areas === false?'0':'1',step:(view?.step ?? p.steps)-1})
  if (!view) for (const [k,v] of Object.entries(item.start || {})) params.set(k,v)
  if (view?.area) params.set('area',view.area)
  if (view?.blob) params.set('drill',view.blob)
  if (view?.review?.view) {
    const r = view.review
    params.set('review','1')
    params.set('step',Number(r.step)-1)
    if (['resource','symbol','search'].includes(r.view)) params.set(r.view,r.key)
    if (r.view === 'history') { params.set('fileHistory','1'); params.set('path',r.key) }
  }
  return 'index.html?'+params
}
async function loadMap() {
  const gen = ++generation
  const item = q(), project = projects[item.project]
  changePhase('loading')
  panel()
  $('prompt').textContent = 'Loading '+project.name
  $('status').textContent = 'Timing starts when the map is ready.'
  // Each new question starts with an independent final-state overview.
  const url = mapURL(item, current().last_view)
  const token = run.id+'/'+item.id
  const prior = mapState()
  if (loaded.startsWith(run.id+'/') && loaded !== token && !current().presented_at &&
      !item.start && prior?.src === project.src && prior.steps === project.steps) {
    frame.contentWindow.aiblobStudyOverview()
    attachMap()
    loaded = token
  }
  const fresh = loaded !== token
  if (fresh) {
    listeners?.abort()
    loaded = ''
    frame.src = url + '&trialQuestion=' + encodeURIComponent(token)
  }
  save()
  for (let i=0; i<200 && gen===generation; i++) {
    const state = mapState()
    if ((!fresh || frame.contentWindow.location.href.endsWith('trialQuestion='+encodeURIComponent(token))) &&
        state?.src === project.src && state.steps === project.steps &&
        (!item.start?.review || current().last_view || state.review?.view)) {
      if (fresh) attachMap()
      loaded = token
      current().presented_at ||= iso()
      explore()
      return
    }
    await new Promise(resolve=>setTimeout(resolve,150))
  }
  if (gen !== generation) return
  $('status').textContent = 'The expected timeline did not load. Check that its JSON is available.'
  button('Retry map',controls,()=>{loaded=''; loadMap()},true)
  button('Finish early',controls,askFinish)
}
function explore() {
  panel()
  changePhase('map')
  lastView = ''
  $('prompt').textContent = q().prompt
  $('status').textContent = current().pins.length ? current().pins.length+' evidence view(s) pinned.' : 'Explore the map. Pin a view if it supports your answer.'
  button('Answer',controls,answer,true)
  button('Pin view',controls,()=>{
    const state = mapState()
    if (state) { current().pins.push({at:iso(),view:state}); event('pin'); save(); $('status').textContent = current().pins.length+' evidence view(s) pinned.' }
  })
  button('Pause',controls,pause)
  button('Finish early',controls,askFinish)
  event('explore')
  traceView()
}
function pause() {
  event('pause', {from:phase})
  changePhase('paused')
  checkpoint()
  showMain('Trial paused')
  button('Resume trial',page,loadMap,true)
  button('Finish early',page,askFinish)
}
function askFinish() {
  if (confirm('Finish this run and reveal the reference answers for submitted questions? The current question will be kept as unfinished.')) finish()
}
function answer() {
  traceView()
  event('answer_open')
  changePhase('answer')
  showMain(q().prompt)
  const c = current(), form = el('form',null,page)
  const selectRadio = (group,label,value,selected,change) => {
    const line = el('label',null,form,{className:'option'})
    const radio = el('input',null,line,{type:'radio', name:group, value, required:true, checked:selected})
    line.append(' '+label)
    radio.onchange = () => {change(value); save()}
  }
  for (const option of [...run.order[run.responses.length].choices,'Cannot tell']) {
    selectRadio('choice',option,option,c.choice===option,v=>{c.choice=v})
  }
  el('h2','How did you reach your answer?',form)
  for (const basis of ['Found evidence on the map','Inferred it','Already knew','Could not determine']) {
    selectRadio('basis',basis,basis,c.basis===basis,v=>{c.basis=v})
  }
  const label = el('label','Optional note or missing evidence',form)
  const note = el('textarea',null,label,{value:c.note,maxLength:1500})
  note.oninput = ()=>{c.note=note.value; scheduleSave()}
  const row = el('div',null,form,{className:'row'})
  el('button','Submit answer',row,{type:'submit',className:'primary'})
  button('Back to map',row,explore)
  button('Pause',row,pause)
  form.onsubmit = e => {
    e.preventDefault()
    if (phase!=='answer' || !c.choice || !c.basis) return
    changePhase('loading')
    const item=q()
    Object.assign(c,{submitted_at:iso(), correct:c.choice===item.choices[0], unknown:c.choice==='Cannot tell',
      reference:{choice:item.choices[0], project:item.project, blob:item.blob, symbol:item.symbol, explanation:item.explanation}})
    run.responses.push(c)
    run.current=null
    checkpoint()
    next()
  }
}
function finish() {
  ++generation
  changePhase('done')
  run.ended_at=iso()
  checkpoint()
  finishPage()
}
function download() {
  const url=URL.createObjectURL(new Blob([JSON.stringify(run,null,2)],{type:'application/json'}))
  const a=el('a',null,page,{href:url,download:'aiblob-study-'+run.id+'.json'})
  a.click(); a.remove(); setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function finishPage() {
  changePhase('done')
  listeners?.abort()
  loaded = ''
  frame.removeAttribute('src')
  showMain('Map review report')
  const answers=run.responses
  el('p',answers.length+' of '+run.order.length+' submitted · '+answers.filter(a=>a.correct).length+' correct · '+answers.filter(a=>a.unknown).length+' marked “Cannot tell”.',page)
  if (run.current) el('p','The report includes the unfinished question and its trace.',page)
  const row=el('div',null,page,{className:'row'})
  button('Download JSON',row,download,true)
  if (verbose) button('Save server copy',row,checkpoint)
  button('All trials',row,home)
  for (const a of answers) {
    const item=bank.get(a.id), ref=a.reference
    const d=el('details',null,page)
    el('summary',(a.correct?'Correct':a.unknown?'Unknown':'Incorrect')+' · '+projects[item.project].name+' · '+item.prompt,d)
    el('p','Your answer was “'+a.choice+'”. '+a.basis+'.',d)
    el('p','Reference answer — '+ref.choice+'. '+ref.explanation,d)
    el('p',secs(a.map_ms)+' exploring · '+secs(a.answer_ms)+' answering · '+a.pins.length+' pinned views.',d)
    const params=new URLSearchParams({src:projects[item.project].src,drill:ref.blob,areas:'0'})
    if (item.start) {
      params.delete('drill')
      for (const [k,v] of Object.entries({...item.start,...item.evidence})) params.set(k,v)
    }
    const firstVisit = a.events.find(e=>e.type==='view' && e.view.blob===ref.blob)
    if (firstVisit?.map_ms != null) el('p','First opened the reference blob after '+secs(firstVisit.map_ms)+' of exploration.',d)
    if (a.note) el('p','Your note — '+a.note,d)
    const trace = el('details',null,d)
    el('summary','Review exploration path',trace)
    const list = el('ol',null,trace)
    for (const evt of a.events) {
      let detail = ''
      if (evt.type === 'view') {
        const v = evt.view
        detail = ['step '+v.step, v.areas ? v.areaName || v.area || 'area overview' : 'blob overview', v.blob,
          v.cluster, v.func, v.file, v.diff && 'diff '+v.diff,
          v.review && ['review',v.review.view,v.review.key,'step '+v.review.step].filter(Boolean).join(' · ')].filter(Boolean).join(' → ')
      } else if (evt.type === 'click') detail = 'Clicked '+evt.control+(evt.target?' · '+evt.target:'')
      else if (evt.type === 'map_search') detail = 'Searched for '+evt.value
      else if (evt.type === 'pointer_dwell') detail = 'Pointer rested on '+evt.target
      else if (evt.type === 'pin') detail = 'Pinned this view'
      if (detail) el('li',secs(Date.parse(evt.at)-Date.parse(a.presented_at))+' · '+detail,list)
    }
    if (a.omitted) el('p',a.omitted+' further events exceeded the trace limit.',trace)
    el('a','Inspect '+ref.symbol,d,{href:'index.html?'+params,target:'_blank',rel:'noopener'})
  }
  storageLabel()
}
document.addEventListener('visibilitychange',()=>{
  clock()
  visible=!document.hidden
  dwell=null
  if (current() && ['answer','map'].includes(phase)) {
    event(visible?'tab_visible':'tab_hidden')
    if (!visible) checkpoint()
  }
})
window.addEventListener('pagehide',()=>{ if (run && !run.ended_at) save() })
setInterval(traceView,200)
setInterval(()=>{ if (visible && current() && ['map','answer'].includes(phase)) checkpoint() },15000)
home()
fetch('study.html',{method:'HEAD',cache:'no-store'}).then(r=>{
  verbose=r.headers.get('X-Aiblob-Study')==='1'
  storageLabel()
}).catch(()=>{})
