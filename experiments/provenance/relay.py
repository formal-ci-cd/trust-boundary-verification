"""Check a finite operation contract on inert controls. Unknown is never negative."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from levels import sha, save, execute, atom, VALUES

PIN='40124a64593463f2a7a67904cbcc9ff1058f9518cd25be73afd7d67add4a5ea7'

def inputs(base):
    f=base/'expectations.json'
    if sha(f)!=PIN:
        raise ValueError('input registry drift')
    rows=json.loads(f.read_text())
    for name,row in rows.items():
        for file,h in row['inputs'].items():
            if sha(base/'cases'/name/file)!=h:
                raise ValueError('input drift')
    return rows

def project(text):
    # Strip observer-owned equations only. A new dependency in a baseline formula
    # survives this transformation, so exact equality is a strong regression check.
    text=re.sub(r'^  next\(lineage_\w+\) := case\n(?:    [^\n]*\n)+  esac;\n','',text,flags=re.M)
    return re.sub(r'^  (?:init\(lineage_\w+\)|lineage_\w+) :[^\n]*\n','',text,flags=re.M)

def compile_pair(d, new, old):
    args=['compile',*sorted(f.name for f in d.glob('*.yml')),'--scenario','scenario.json',
          '--trace-write-scope','contents','--trace-member-receipts','--trace-uses']
    subprocess.run([old,*args,'--output','old.smv'],cwd=d,check=True,capture_output=True)
    before=json.loads((d/'old.smv.map.json').read_text())
    src,=[o for o in before['objects'] if o.get('initial') or o['name']=='release-data']
    member,=[m for m in before['members'] if m['object']==src['id']]
    key=src['id']+':'+member['relative_path']
    subprocess.run([new,*args,'--trace-lineage',key,'--output','model.smv'],cwd=d,check=True,capture_output=True)
    if project((d/'model.smv').read_text())!=(d/'old.smv').read_text():
        raise ValueError('changed original equations')
    mapping=json.loads((d/'model.smv.map.json').read_text())
    if mapping['lineage']['source']!=key:
        raise ValueError('wrong seed')
    return mapping

def contract(m, job, scope, marker):
    # Observable result at termination. A missing marker encodes no operation.
    # The policy, not the local filesystem, requires the named privilege.
    target='file_j'+str(job)+'_'+atom(marker)
    content=target+'_content'
    if target not in m['variables'] or content not in m['variables']:
        raise ValueError('no operation record')
    right=m['lineage']['rights'][str(job)][scope]
    return dict(called=target,permitted=f'({right} & {target})',
                affected=f'({target} & '+m['lineage']['states'][target+'_shared']+')'),content

def queries(m):
    jobs=m['ir']['jobs']
    j,=[i for i,x in enumerate(jobs) if x['id']=='inspect']
    site,=[s for s in m['use_sites'] if s['job']==j and s['kind']=='file-read']
    if site['step']!=1 or not site['file'].startswith('/workspace/final/'):
        raise ValueError('wrong reader')
    obj,=[o['id'] for o in m['objects'] if o['name']=='relay']
    member,=[x for x in m['members'] if x['object']==obj]
    receipt,=[r for r in m['member_receipts'] if r['job']==j and r['object']==obj]
    source,=[r for r in m['member_receipts'] if r['object']==m['lineage']['source'].split(':')[0]]
    if receipt['destination']!=site['file']:
        raise ValueError('different member')
    ok=[f'pc_j{j} = done',f'!cancelled_j{j}']
    for i,job in enumerate(jobs):
        ok.extend(f'outcome_j{i}_s{k} = '+atom('success') for k in range(len(job['steps'])))
    done=' & '.join(ok)
    traced=m['lineage']['reads'][site['symbol']]
    predicates,argument=contract(m,j,'contents','/workspace/operation.txt')
    predicates.update(receive=receipt['received'],seed=source['untrusted'],
                      read=site['content_flag'],trace=traced,use=traced+'_write_contents',
                      snapshot=m['lineage']['snapshots'][member['presence']],
                      legacy=site['scoped_write']['contents'])
    q={'complete':done}
    for k,v in predicates.items():
        q[k]=done+' & '+v
        q['not'+k]=done+' & !('+v+')'
    # Compare with all members of a predeclared finite observation alphabet.
    for k,symbol,guard,values in [('arg',argument,predicates['called'],(*VALUES,'fixed')),
                                  ('value',site['content_value'],site['content_flag'],VALUES)]:
        domain=m['variables'][symbol]['domain']
        terms=[]
        for word in values:
            term=atom(word+'\n')
            if term in re.findall(r'\w+',domain):
                terms.append(f'{symbol} = {term}')
                q[k+word]=f'{done} & {guard} & '+terms[-1]
        if not terms:
            raise ValueError('missing alphabet')
        q[k+'other']=f'{done} & {guard} & !('+' | '.join(terms)+')'
    return q

def decode(a):
    if not a['complete']:
        raise ValueError('empty premise')
    obs={}
    for k in [n[3:] for n in a if n.startswith('not')]:
        if a[k]==a['not'+k]:
            raise ValueError('ambiguous '+k)
        obs[k]=a[k]
    if not (obs['seed'] and obs['receive'] and obs['read']):
        raise ValueError('missing transfer')
    for key in ('arg','value'):
        answers=[k[len(key):] for k,v in a.items() if k.startswith(key) and v]
        if 'other' in answers or len(answers)!=int(key=='value' or obs['called']):
            raise ValueError('nonunique '+key)
        obs[key]=answers[0] if answers else None
    return obs

def score(row,obs):
    e=row['expected']
    expected=dict(trace=e['forwarded'],snapshot=e['forwarded'],use=e['use'],legacy=e['use'],
                  value=e['read'],called=e['called'],permitted=e['permitted'],arg=e['argument'],
                  affected=e['forwarded'] and row['params'][2]!='constant' and e['called'])
    return sorted(k for k,v in expected.items() if obs[k]!=v)

def run(base, out, new, old):
    out.mkdir()
    solver=shutil.which('NuSMV')
    rows=inputs(base)
    with (out/'runs.jsonl').open('x') as log:
        for name,row in rows.items():
            d=out/name
            d.mkdir()
            for f in row['inputs']:
                shutil.copyfile(base/'cases'/name/f,d/f)
            result=dict(name=name)
            try:
                m=compile_pair(d,new,old)
                result.update(smv=sha(d/'model.smv'),baseline=sha(d/'old.smv'),limits=m['lineage']['limits'])
                q=queries(m)
                save(d/'queries.json',q)
                a=execute(d,q,solver)
                result.update(answers=a,log=sha(d/'probe.out'),query=sha(d/'queries.json'))
                obs=decode(a)
                bad=score(row,obs)
                result.update(observed=obs,differences=bad,status='mismatch' if bad else 'match')
            except (ValueError,KeyError,subprocess.CalledProcessError) as exc:
                result.update(status='unknown',reason=str(exc)[:150])
                if isinstance(exc,subprocess.CalledProcessError):
                    (d/'compile-error.txt').write_bytes(exc.stderr)
            print(json.dumps(result),file=log,flush=True)
    runs=list(map(json.loads,(out/'runs.jsonl').read_text().splitlines()))
    save(out/'versions.json',dict(registry=PIN,new=sha(new),old=sha(old),solver=sha(Path(solver))))
    print(Counter(r['status'] for r in runs),Counter(r.get('reason') for r in runs))

if __name__=='__main__':
    run(*(Path(p).resolve() for p in sys.argv[1:]))
