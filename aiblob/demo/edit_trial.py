"""Freeze the local ImageBreaker sources and derive line-linked diagrams for the edit trial."""
import argparse
from bisect import bisect_right
import hashlib
import json
import re
from pathlib import Path
import subprocess

from lang_js import _TS

FILES = ('game/ui.ts', 'game/state.ts', 'game/progress.ts', 'game/config.ts')


def walk(node):
    yield node
    for child in node.named_children:
        yield from walk(child)


def extract(path, raw):
    tree = _TS.parse(raw)
    if tree.root_node.has_error:
        raise ValueError(f'{path} contains a syntax error')
    starts = [0] + [i+1 for i, b in enumerate(raw) if b == 10]

    def line(n):
        return bisect_right(starts, n.start_byte)

    def part(n):
        return raw[n.start_byte:n.end_byte].decode()

    def label(n):
        return {'text': ' '.join(part(n).split()), 'line': line(n)}

    functions = []
    for fn in walk(tree.root_node):
        if fn.type not in ('function_declaration', 'method_definition'):
            continue
        flow = []
        for n in walk(fn.child_by_field_name('body')):
            if n.type == 'call_expression' and n.child_by_field_name('arguments') is not None:
                template = n.child_by_field_name('arguments')
                tag = n.child_by_field_name('function')
                if template.type == 'template_string' and tag and part(tag) == 'html':
                    # Only literal button labels with this template's own click binding.
                    # Dynamic labels still expose their TypeScript branch independently.
                    parts = template.named_children
                    for before, expr, after in zip(parts, parts[1:], parts[2:]):
                        if (before.type != 'string_fragment' or expr.type != 'template_substitution'
                                or after.type != 'string_fragment' or not expr.named_children):
                            continue
                        if not re.search(r'<button\b[^<>]*@click\s*=\s*$', part(before), re.I):
                            continue
                        match = re.match(r'\s*>\s*([^<>]+?)\s*</button\s*>', part(after), re.I)
                        if match:
                            label_line = line(after) + part(after)[:match.start(1)].count('\n')
                            flow.append({'kind':'button','parts':[
                                {'text':match[1].strip(),'line':label_line}, label(expr.named_children[0])]})
            if n.type == 'ternary_expression':
                nodes = [n.child_by_field_name(k) for k in ('condition', 'consequence', 'alternative')]
                kind = 'choice'
            elif n.type == 'if_statement':
                nodes = [n.child_by_field_name(k) for k in ('condition','consequence')]
                kind = 'guard'
            elif n.type == 'pair':
                nodes = [n.child_by_field_name(k) for k in ('key','value')]
                kind = 'field'
            elif n.type == 'call_expression' and n.child_by_field_name('function') is not None:
                args = n.child_by_field_name('arguments')
                if args is None or args.type != 'arguments':
                    continue
                nodes = [n.child_by_field_name('function'), *args.named_children]
                kind = 'call'
            elif n.type == 'return_statement' and n.named_child_count == 1:
                nodes = [n.named_children[0]]
                kind = 'return'
            else:
                continue
            if any(v is None or v.end_byte-v.start_byte > 140 for v in nodes):
                continue
            flow.append({'kind':kind,'parts':[label(v) for v in nodes]})
        functions.append({'name':part(fn.child_by_field_name('name')), 'start':line(fn),
                          'end':bisect_right(starts, fn.end_byte-1), 'flow':flow})
    return {'path':path,'sha256':hashlib.sha256(raw).hexdigest(),'source':raw.decode(),'functions':functions}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout',type=Path)
    args = parser.parse_args()
    files = [extract(p,(args.checkout/p).read_bytes()) for p in FILES]
    rev = subprocess.check_output(['git','-C',str(args.checkout),'rev-parse','HEAD'],text=True).strip()
    dest = Path(__file__).resolve().parents[1]/'web'/'edit-trial-data.json'
    dest.write_text(json.dumps(dict(base=rev,files=files),ensure_ascii=False,separators=(',',':'))+'\n')
