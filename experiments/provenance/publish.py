"""Check the operation on a second artifact snapshot rather than just a local record."""
from pathlib import Path
import json
import shutil
import sys
from levels import save,sha,atom,execute
from relay import inputs,compile_pair,queries,decode,score

UPLOAD="""      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        with:
          name: observed-result
          path: operation.txt
          if-no-files-found: warn
"""

def run(base,out,binary,baseline):
    out.mkdir()
    results={}
    for name,row in inputs(base).items():
        medium,mode,op,value,right=row['params']
        if medium!='cache' or mode not in ('direct','replace'):
            continue
        d=out/name
        d.mkdir()
        shutil.copyfile(base/'cases'/name/'scenario.json',d/'scenario.json')
        (d/'0.yml').write_text((base/'cases'/name/'0.yml').read_text()+UPLOAD)
        m=compile_pair(d,binary,baseline)
        obj,=[o for o in m['objects'] if o['name']=='observed-result']
        member,=[r for r in m['members'] if r['object']==obj['id']]
        q=queries(m)
        done=q['complete']
        present=member['presence']
        traced=m['lineage']['snapshots'][present]
        terminal=member['source_file']
        if not terminal.endswith('_'+atom('/workspace/operation.txt')):
            raise ValueError('wrong file')
        for k,term in dict(saved=obj['id'],member=present,carried=traced).items():
            q[k]=done+' & '+term
            q['not'+k]=done+' & !'+term
        q['different']=f"{done} & {present} & !({present}_content = {terminal}_content)"
        q['joint']=q['use']+' & '+obj['id']+' & '+traced
        save(d/'queries.json',q)
        result=dict(smv=sha(d/'model.smv'),yaml=sha(d/'0.yml'),status='unknown')
        try:
            a=execute(d,q,shutil.which('NuSMV'))
            obs=decode(a)
            errors=score(row,obs)
            expected=row['expected']['called']
            carried=expected and mode=='direct' and op!='constant'
            truth=dict(saved=expected,member=expected,carried=carried,different=False,
                       joint=carried and right=='write')
            errors.extend(k for k,v in truth.items() if a[k]!=v)
            result.update(answers=a,obs=obs,bad=errors,status='mismatch' if errors else 'match')
        except ValueError as exc:
            result.update(reason=str(exc))
        results[name]=result
    if len(results)!=24:
        raise ValueError('input drift')
    save(out/'results.json',results)
    print(sum(r['status']=='match' for r in results.values()),len(results))

if __name__=='__main__':
    run(*(Path(f).resolve() for f in sys.argv[1:]))
