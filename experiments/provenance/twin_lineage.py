"""Vary source identity while keeping content, path AND trust identical."""
from itertools import product
import json
from pathlib import Path
import shutil
import subprocess
import sys
from levels import atom, execute, sha, save
from selection import generate

def run(binary, out, compact=False, constrained=False):
    if compact and constrained:
        raise ValueError('select a single priority encoding')
    flags = ['--compact-cache-priority'] if compact else ['--constrain-cache-priority'] if constrained else []
    out.mkdir()
    rows=[]
    for exact,newer,replace in product(('A','B','neither'),'AB',(False,True)):
        selected=newer if exact=='neither' else exact
        d=out/f'{exact}-{newer}-{int(replace)}'
        generate(d,exact,newer,'A',replace)
        scenario=json.loads((d/'scenario.json').read_text())
        for obj in scenario['cache_inventory']:
            obj['untrusted']=True
        save(d/'scenario.json',scenario)
        cmd=[binary,'compile','0.yml','--scenario','scenario.json','--trace-uses',
             '--trace-member-receipts','--trace-write-scope','contents','--output']
        subprocess.run(cmd+['plain.smv'],cwd=d,check=True,capture_output=True)
        m=json.loads((d/'plain.smv.map.json').read_text())
        identities={o['inventory_id']:o['id'] for o in m['objects'] if o.get('initial')}
        if set(identities)!=set('AB'):
            raise ValueError('bad inventory')
        for origin in 'AB':
            w=d/origin
            w.mkdir()
            key=identities[origin]+':a'
            subprocess.run(cmd[:-1]+flags+['--trace-lineage',key,'--output',str(w/'model.smv')],
                           cwd=d,check=True,capture_output=True)
            mapping=json.loads((w/'model.smv.map.json').read_text())
            site,=[s for s in mapping['use_sites'] if s['kind']=='file-read']
            receipt,=[r for r in mapping['member_receipts'] if r['object']==identities[origin]]
            trace=mapping['lineage']['reads'][site['symbol']]
            done='pc_j0 = done & !cancelled_j0 & '+' & '.join(
                f'outcome_j0_s{i} = '+atom('success') for i in range(3))
            terms=dict(received=receipt['received'],trace=trace,legacy=site['scoped_write']['contents'],
                       read=site['content_flag']+' & '+site['content_value']+' = '+atom('witness\n'))
            q=dict(complete=done)
            for k,v in terms.items():
                q[k]=done+' & ('+v+')'
                q['not'+k]=done+' & !('+v+')'
            expected=dict(received=selected==origin,trace=selected==origin and not replace,
                          legacy=not replace,read=True)
            save(w/'queries.json',q)
            r=dict(selector=exact,newer=newer,replaced=replace,origin=origin,
                   smv=sha(w/'model.smv'),expected=expected)
            try:
                a=execute(w,q,shutil.which('NuSMV'))
                if not a['complete'] or any(a[k]==a['not'+k] for k in terms):
                    raise ValueError('ambiguous or empty')
                r.update(answers=a,status='match' if all(a[k]==v for k,v in expected.items()) else 'mismatch')
            except ValueError as exc:
                r.update(status='unknown',error=str(exc))
            rows.append(r)
    save(out/'summary.json',dict(compiler=sha(binary),compact=compact,cases=rows,**({'constrained':True} if constrained else {})))
    print('matches',sum(r['status']=='match' for r in rows),'of',len(rows))

if __name__=='__main__':
    if sys.argv[3:] not in ([],['--compact'],['--constrained']):
        raise ValueError('expected --compact or --constrained')
    run(*(Path(x).resolve() for x in sys.argv[1:3]),compact=sys.argv[3:]==['--compact'],
        constrained=sys.argv[3:]==['--constrained'])
