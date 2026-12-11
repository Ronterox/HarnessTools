const TASKS = [
  {id:'finish',group:'visible',prompt:'On the solved screen, change the final-level button from “Finish → Gallery” to “Open collection”. Keep the intermediate-level button as it is.',
    path:'game/ui.ts',fn:'revealView',old:'"Finish → Gallery"',next:'"Open collection"'},
  {id:'locked',group:'visible',prompt:'On a locked level card, change the hover title to “Finish the previous level”. An unlocked card must still show its level number.',
    path:'game/ui.ts',fn:'levelCard',old:'"Locked — solve previous levels first"',next:'"Finish the previous level"'},
  {id:'profile',group:'nonvisual',prompt:'A player with no stored progress should start with 3 gold. Preserve the balance when a valid existing profile is loaded.',
    path:'game/progress.ts',fn:'emptyData',old:'gold: 0',next:'gold: 3'},
  {id:'blocked',group:'nonvisual',prompt:'The board generator currently guarantees at least one blocked tile. Raise the minimum to 2. Keep the percentage and rounding for larger boards.',
    path:'game/config.ts',fn:'blockedCountForSize',old:'Math.max(1,',next:'Math.max(2,'}
];
const KEY='aiblob.edit-trial.v1';
const root=document.querySelector('#trial');
let corpus, units, run, last, screen, verbose=false, syncQueue=Promise.resolve();
const coin=()=>crypto.getRandomValues(new Uint8Array(1))[0]%2;
const now=()=>new Date().toISOString();
function el(tag,text,cls) {
  const n=document.createElement(tag);
  if(text!=null) n.textContent=text;
  if(cls) n.className=cls;
  return n;
}
function button(text,action,cls) {
  const n=el('button',text,cls); n.onclick=action; return n;
}
function save() {
  if(!run) return;
  run.revision++;
  try {localStorage.setItem(KEY,JSON.stringify(run));} catch { /* download remains available */ }
}
function checkpoint() {
  save();
  if(!verbose) return;
  const body=JSON.stringify(run), id=run.id;
  syncQueue=syncQueue.then(async()=>{
    await fetch('/study/runs/'+id,{method:'POST',headers:{'Content-Type':'application/json'},body});
  }).catch(()=>{}); // Browser copy and JSON export stay available offline.
}
function clock() {
  const t=performance.now();
  if(last!=null && screen==='edit' && run.current) run.current.ms+=t-last;
  last=screen==='edit' && !document.hidden ? t : null;
}
function event(type,data={}) {
  clock();
  const c=run.current;
  if(c.events.length<3000) c.events.push({ms:Math.round(c.ms),type,...data});
  else c.omitted++;
  save();
}
function download(name,data,type) {
  const url=URL.createObjectURL(new Blob([data],{type}));
  const a=el('a'); a.href=url; a.download=name; a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function home() {
  screen='home';last=null;
  root.replaceChildren(el('h1','Edit ImageBreaker'),el('p','Four small changes in a frozen copy of four game modules. Search as you would in an editor, select a source line and edit its literal. Two tasks also offer a logic diagram. Each task starts from the original snapshot.'),
    el('p','The timer counts visible editing time. The report records searches, selected lines, and submitted edits. You can stop on any task. Results appear after the round.'),
    button(run && !run.ended_at?'Resume this round':'Start four edits',()=>run && !run.ended_at ? next() : start(),'primary'));
  const symbols=el('a','Browse ImageBreaker behavior symbols');
  symbols.href='symbols.html'; const link=el('p'); link.append(symbols); root.append(link);
  if(run?.ended_at) root.append(button('Last report',report));
  else if(run) root.append(button('Download progress',()=>download('aiblob-study-'+run.id+'.json',JSON.stringify(run,null,2),'application/json')));
}
function start() {
  // Each kind gets both treatments. ABBA / BAAB counterbalances early and late exposure.
  const pairs=['visible','nonvisual'].map(g=>TASKS.filter(t=>t.group===g));
  for(const pair of pairs) if(coin()) pair.reverse();
  if(coin()) pairs.reverse();
  const ordered=[pairs[0][0],pairs[1][0],pairs[0][1],pairs[1][1]];
  const logicFirst=Boolean(coin());
  run={version:1,id:crypto.randomUUID(),scope:'imagebreaker-edit-v1',started_at:now(),revision:0,
    files:Object.fromEntries(corpus.files.map(f=>[f.path,f.sha256])),base:corpus.base,
    order:ordered.map((t,i)=>({id:t.id,group:t.group,mode:((i===0||i===3)===logicFirst)?'logic':'source'})),
    responses:[],current:null}; next();
}
function next() {
  if(run.responses.length===run.order.length) {run.ended_at=now();run.current=null;checkpoint();report();return;}
  const assignment=run.order[run.responses.length],task=TASKS.find(t=>t.id===assignment.id);
  run.current||={...assignment,prompt:task.prompt,presented_at:now(),ms:0,events:[],omitted:0,
    query:'',unit:null,line:null,edit:null,firstTargetMs:null};
  const c=run.current;
  screen='edit'; last=document.hidden?null:performance.now();
  const header=el('header'),grid=el('div',null,'cols'),sidebar=el('aside',null,'pane'),pane=el('section',null,'pane');
  header.append(el('small',`ImageBreaker · ${run.responses.length+1} of 4 · ${c.mode==='logic'?'Source + logic':'Source'}`),el('h1',task.prompt));
  const input=el('input');input.type='search';input.placeholder='Find text, symbol or file';input.ariaLabel='Search frozen source';input.value=c.query;
  const hits=el('div');hits.id='hits'; sidebar.append(input,hits);grid.append(sidebar,pane);
  const controls=el('div',null,'tools');
  controls.append(button('Pause',()=>{event('pause');home();}),button('Cannot finish this edit',()=>submit(true)));
  root.replaceChildren(header,grid,controls);
  function drawHits() {
    const cue=input.value.trim().toLowerCase(),words=cue.split(/\s+/).filter(Boolean);
    const results=[];
    for(const u of units) {
      const name=(u.file.path+' '+u.name).toLowerCase();
      const index=cue?u.lines.findIndex(l=>l.toLowerCase().includes(cue)):-1;
      const full=name+' '+u.text;
      if(words.some(w=>!full.includes(w))) continue;
      results.push({u,index,score:!cue?0:name.includes(cue)?3:index>=0?2:1});
    }
    results.sort((a,b)=>b.score-a.score);
    hits.replaceChildren(el('small',results.length+' locations'));
    for(const {u,index} of results) {
      const row=button(u.name,()=>openUnit(u,index),'hit');
      row.append(el('small',u.file.path+' · '+(index>=0?u.lines[index].trim():u.start)));
      if(c.mode==='logic' && cue) {
        const fact=u.flow?.find(f=>f.parts.some(p=>p.text.toLowerCase().includes(cue)));
        if(fact) row.append(el('small',fact.kind+' · '+fact.parts.map(p=>p.text).join(' → '),'logic-hit'));
      }
      hits.append(row);
    }
  }
  function openUnit(u,index,restore=false) {
    if(!restore) {
      c.unit=u.key;c.line=null;c.edit=null;
      clock();
      if(c.firstTargetMs===null && u.file.path===task.path && u.name===task.fn) c.firstTargetMs=Math.round(c.ms);
      event('open',{unit:u.key});
    }
    pane.replaceChildren(el('h2',u.name),el('small',u.file.path+' · lines '+u.start+'–'+u.end));
    const code=el('div',null,'source'),lineNodes=new Map(),editor=el('div');
    if(c.mode==='logic' && u.flow?.length) {
      const logic=el('div');logic.id='logic'; logic.append(el('small','Logic · select an expression to edit its source'));
      const labels={button:['button','click'],choice:['if','yes','no'],guard:['if','then'],field:['field','value'],return:['return']};
      for(const fact of u.flow) {
        const row=el('div',null,'flow');
        fact.parts.forEach((p,i)=>row.append(el('small',labels[fact.kind]?.[i] ?? (i===0?'call':'input')),
          button(p.text,()=>choose(p.line,'logic'))));
        logic.append(row);
      }
      pane.append(logic);
    }
    u.lines.forEach((str,i)=>{
      const line=u.start+i;
      const b=button(line+'   '+str,()=>choose(line,'source'));
      b.ariaLabel='Edit line '+line; code.append(b,el('br'));lineNodes.set(line,b);
    });
    pane.append(code,editor);
    function choose(line,via,keep=false) {
      if(!keep) {c.line=line;c.edit=u.file.lines[line-1];event('select',{unit:u.key,line,via});}
      for(const [n,b] of lineNodes) b.setAttribute('aria-current',String(n===line));
      const input=el('textarea',null,'edit');input.rows=2; input.ariaLabel='Replacement line';input.value=c.edit;
      input.oninput=()=>{c.edit=input.value;save();};
      editor.replaceChildren(el('small','Replace the literal on line '+line),input,button('Submit edit',()=>submit(false),'primary'));
      if(!keep) input.focus();
    }
    if(restore && c.line!==null) choose(c.line,'restore',true);
    else if(index>=0) code.scrollTop=lineNodes.get(u.start+index).offsetTop-lineNodes.get(u.start).offsetTop;
  }
  function submit(skip) {
    clock();
    const u=units.find(x=>x.key===c.unit);
    const orig=u?.file.lines[c.line-1];
    const expected=orig?.replace(task.old,task.next);
    const correct=!skip && u?.file.path===task.path && u.name===task.fn && orig?.includes(task.old)
      && (c.edit?.trim()===expected.trim() ||
          (task.next.startsWith('"') && c.edit?.trim()===orig.replace(task.old,"'"+task.next.slice(1,-1)+"'").trim()));
    const patch=!skip && c.edit!==orig && !/[\r\n]/.test(c.edit) ? oneLinePatch(u.file,c.line,c.edit) : null;
    run.responses.push({...c,ms:Math.round(c.ms),correct:Boolean(correct),skipped:skip,patch,submitted_at:now()});
    run.current=null;screen='between';last=null;save();
    reflect();
  }
  function reflect() {
    const r=run.responses.at(-1);
    const familiar=el('select');
    familiar.ariaLabel='Prior familiarity';
    for(const value of ['Prior familiarity (optional)','New to me','Recognized the feature','Already knew the edit location']) {
      const opt=el('option',value);familiar.append(opt);
    }
    familiar.onchange=()=>{r.familiarity=familiar.selectedIndex?familiar.value:null;save();};
    const note=el('textarea');note.placeholder='What helped or slowed you down? (optional)';note.ariaLabel='Edit feedback';
    note.oninput=()=>{r.note=note.value;save();};
    checkpoint();
    root.replaceChildren(el('h1','Edit recorded'),familiar,note,button(run.responses.length===4?'See results':'Start next edit',()=>{checkpoint();next();},'primary'));
  }
  input.oninput=()=>{c.query=input.value;event('search',{query:c.query});drawHits();};
  drawHits();
  const restored=units.find(u=>u.key===c.unit);
  if(restored) openUnit(restored,-1,true);
  else pane.append(el('p','Select a search result to inspect and edit its source.'));
  event('present');
}
function oneLinePatch(file,line,value) {
  const start=Math.max(1,line-3),end=Math.min(file.lines.length,line+3);
  const rows=file.lines.slice(start-1,end).flatMap((s,i)=>start+i===line?['-'+s,'+'+value]:[' '+s]);
  return ['--- a/'+file.path,'+++ b/'+file.path,`@@ -${start},${end-start+1} +${start},${end-start+1} @@`,...rows,''].join('\n');
}
function report() {
  screen='done';last=null;
  root.replaceChildren(el('h1','Edit trial results'));
  for(const mode of ['source','logic']) {
    const rs=run.responses.filter(r=>r.mode===mode);
    root.append(el('p',`${mode==='source'?'Source':'Source + logic'} · ${rs.filter(r=>r.correct).length}/${rs.length} correct · ${(rs.reduce((n,r)=>n+r.ms,0)/1000).toFixed(1)} s total`));
  }
  for(const r of run.responses) {
    const row=el('div',null,'row');
    row.append(el('strong',r.prompt),el('p',`${r.correct?'Requested edit':r.skipped?'Skipped':'Different edit'} · ${r.mode} · ${(r.ms/1000).toFixed(1)} s`),
      el('small',r.unit ? r.unit+(r.line?' · line '+r.line:''):'No location selected'));
    if(r.firstTargetMs!=null) row.append(el('p',`Opened the target function at ${(r.firstTargetMs/1000).toFixed(1)} s · ${((r.ms-r.firstTargetMs)/1000).toFixed(1)} s afterward`));
    if(r.familiarity || r.note) row.append(el('p',[r.familiarity,r.note].filter(Boolean).join(' · ')));
    if(r.patch) row.append(button('Download patch',()=>download(r.id+'.patch',r.patch,'text/plain')));
    root.append(row);
  }
  root.append(button('Download results JSON',()=>download('aiblob-study-'+run.id+'.json',JSON.stringify(run,null,2),'application/json'),'primary'));
}
document.addEventListener('visibilitychange',()=>{clock();save();});
window.addEventListener('pagehide',()=>{clock();save();});
try {
  const response=await fetch('edit-trial-data.json');if(!response.ok) throw Error('Snapshot unavailable');
  verbose=response.headers.get('X-Aiblob-Study')==='1';
  corpus=await response.json();units=[];
  for(const file of corpus.files) {
    file.lines=file.source.replace(/\n$/,'').split('\n');
    const add=(name,start,end,flow)=>{
      const lines=file.lines.slice(start-1,end);
      units.push({key:file.path+'#'+name+':'+start,file,name,start,end,lines,flow,text:lines.join('\n').toLowerCase()});
    };
    let from=1;
    for(const f of file.functions) {
      if(f.start>from && file.lines.slice(from-1,f.start-1).some(s=>s.trim())) add('Module · line '+from,from,f.start-1,[]);
      add(f.name,f.start,f.end,f.flow);from=f.end+1;
    }
    if(from<=file.lines.length) add('Module · line '+from,from,file.lines.length,[]);
  }
  run=JSON.parse(localStorage.getItem(KEY)||'null');
  if(run && corpus.files.some(f=>f.sha256!==run.files?.[f.path])) { screen='done';root.replaceChildren(el('h1','The recorded source has changed'),button('Download previous run',()=>download('aiblob-study-'+run.id+'.json',JSON.stringify(run),'application/json')),button('Start with new snapshot',start)); }
  else if(run?.ended_at) report(); else home();
} catch(e) {root.textContent='Trial unavailable. '+e.message;}
