import ts from 'typescript';
const esc = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const span = (kind, s) => '<span class="' + kind + '">' + esc(s) + '</span>';

function color(code, types = false) {
  const scan = ts.createScanner(ts.ScriptTarget.Latest, false, ts.LanguageVariant.Standard, code);
  let out = '';
  for (let k = scan.scan(); k !== ts.SyntaxKind.EndOfFileToken; k = scan.scan()) {
    const t = scan.getTokenText(),
      after = code.slice(scan.getTextPos());
    if (k === ts.SyntaxKind.StringLiteral || k === ts.SyntaxKind.NoSubstitutionTemplateLiteral)
      out += span('str', t);
    else if (types && /^[\w$]+$/.test(t)) out += span(/^\s*\??:/.test(after) ? 'var' : 'type', t);
    else if (k >= ts.SyntaxKind.FirstKeyword && k <= ts.SyntaxKind.LastKeyword) out += span('kw', t);
    else if (k === ts.SyntaxKind.Identifier) out += span(/^\s*\(/.test(after) ? 'fn' : 'var', t);
    else out += esc(t);
  }
  return out;
}

function rowHTML(row) {
  const at = row.s.lastIndexOf(' → ');
  if (at < 0) return color(row.s);
  const right = row.s.slice(at + 3),
    colon = right.indexOf(': ');
  return (
    color(row.s.slice(0, at)) +
    ' → ' +
    (colon < 0 ? color(right) : color(right.slice(0, colon)) + ': ' + color(right.slice(colon + 2), true))
  );
}

export function render(file, scopes) {
  const byId = new Map(scopes.map((s) => [s.id, s]));
  const children = new Map();
  for (const s of scopes) {
    if (!children.has(s.parent)) children.set(s.parent, []);
    children.get(s.parent).push(s);
  }
  const ref = (id, label) => '<a href="#' + esc(id) + '">' + label + '</a>';
  function index(s) {
    return (
      '<li>' +
      ref(s.id, esc(s.hint || s.title) + ' <small>L' + s.line + '</small>') +
      (children.has(s.id) ? '<ul>' + children.get(s.id).map(index).join('') + '</ul>' : '') +
      '</li>'
    );
  }
  function panel(s) {
    const parent = byId.get(s.parent);
    let count = 0;
    const variables = s.variables.map(
      (v) => '\t\t\t\t- ' + span('var', v.name) + ' → ' + color(v.type, true),
    );
    const rows = s.rows.map((row) => {
      const number = row.continuation ? '   ' : String(++count) + '. ';
      const content = rowHTML(row);
      return '\t\t\t\t' + number + (row.link ? ref(row.link, content) : content);
    });
    const groups = [variables.join('\n'), rows.join('\n')].filter(Boolean);
    return (
      '<section id="' +
      s.id +
      '"' +
      (parent ? ' hidden' : '') +
      '><div class="location">' +
      (parent ? ref(parent.id, '↑ ' + esc(parent.hint || parent.title)) + ' · ' : '') +
      esc(file) +
      ' · L' +
      s.line +
      '–' +
      s.end +
      '</div><pre class="summary"><code>' +
      color(s.title) +
      (s.hint ? '  ' + span('comment', '// ' + s.hint) : '') +
      '\n' +
      groups.join('\n\n') +
      '</code></pre>' +
      '<details><summary>Source · L' +
      s.line +
      '–' +
      s.end +
      '</summary><pre><code>' +
      esc(s.source) +
      '</code></pre></details></section>'
    );
  }
  return (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>' +
    esc(file) +
    ' · Branch summaries</title><style>' +
    css +
    '</style></head><body><aside><h1>' +
    esc(file) +
    '</h1><nav aria-label="Scopes"><ul>' +
    index(scopes[0]) +
    '</ul></nav></aside><main>' +
    scopes.map(panel).join('') +
    '</main><script>' +
    client +
    '</script></body></html>'
  );
}

const css = `
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#172128;color:#d0d9df;font:15px/1.5 system-ui,sans-serif;display:grid;grid-template-columns:minmax(215px,24vw) minmax(0,1fr)}
aside{height:100vh;overflow:auto;padding:18px 12px;background:#121b20;border-right:1px solid #34464f}h1{font:600 18px ui-monospace,monospace;margin:0 8px 12px}
ul{list-style:none;padding:0;margin:0}ul ul{margin-left:7px;padding-left:5px;border-left:1px solid #36454c}
a{color:inherit;text-decoration:none}nav a{display:block;padding:4px 5px;border-radius:4px;overflow-wrap:anywhere;font-size:13px}nav small,.location,.comment,summary{color:#a8b4bc}
nav a[aria-current=page],nav a:hover{background:#283943;color:#eaf6ff}a:focus-visible,summary:focus-visible{outline:2px solid #9dd8ff}
main{padding:22px;min-width:0}pre{margin:16px 0 24px;overflow:auto;tab-size:4;font:15px/1.65 "IBM Plex Mono",ui-monospace,monospace}code{font:inherit}
.summary a{text-decoration:underline dotted #667983;text-underline-offset:3px}.location{font-size:13px}.location a:hover{text-decoration:underline}
.var{color:#9dd8ff}.type{color:#a5dfaa}.fn{color:#f4cf88}.str{color:#f5bca2}.kw{color:#d3b7f6}
details{border-top:1px solid #34464f;padding-top:10px}summary{cursor:pointer}
@media(max-width:720px){body{display:block}aside{height:auto;max-height:27vh;border-right:0;border-bottom:1px solid #34464f}main{padding:12px}pre{font-size:13px;tab-size:2}}
`;
const client = `
const panels=[...document.querySelectorAll('main section')];
const links=[...document.querySelectorAll('nav a')];
function show(){
  const selected=panels.find(el=>'#'+el.id===location.hash)||panels[0];
  for(const el of panels) el.hidden=el!==selected;
  for(const a of links) if(a.hash==='#'+selected.id) a.setAttribute('aria-current','page'); else a.removeAttribute('aria-current');
}
addEventListener('hashchange',show);show();
`;
