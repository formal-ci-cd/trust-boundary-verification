'use strict';
// Indentation and identifier format are the output grammar of src/smv.rs, not a general SMV parser.
const Rules = (() => {
  function index(text) {
    const lines = text.split('\n');
    if (lines.at(-1) === '') lines.pop();
    const blocks = new Map();
    for (let i=0; i<lines.length; i++) {
      const match = /^  (init|next)\((\w+)\) := /.exec(lines[i]);
      const variable = /^  (\w+) (:=|:) /.exec(lines[i]);
      const ctl = /^CTLSPEC NAME (\w+) :=/.exec(lines[i]);
      if (!match && !variable && !ctl) continue;
      const key = match?.[2] || variable?.[1] || ctl[1];
      const kind = match?.[1] || (ctl ? 'CTLSPEC' : variable[2] === ':=' ? 'DEFINE' : 'VAR');
      let end = i;
      if (kind === 'next' && lines[i].endsWith(':= case')) {
        while (end < lines.length && lines[end] !== '  esac;') end++;
        if (end === lines.length) throw Error('SMVの更新式が閉じていません');
      }
      if (!blocks.has(key)) blocks.set(key, []);
      blocks.get(key).push({kind, start:i, end});
      i=end;
    }
    return {lines, blocks};
  }
  function decode(x) {
    if (x == null) return '—';
    if (/^v(?:[0-9a-f]{2})*$/i.test(x)) {
      try {
        return new TextDecoder('utf-8',{fatal:true}).decode(Uint8Array.from(x.slice(1).match(/../g) || [],s=>parseInt(s,16))).replaceAll('\n','↵') || '""';
      } catch { return x; }
    }
    return x;
  }
  function node(view,event) {
    return view?.jobs[event?.job]?.nodes.find(n=>n.id===(event.acted===undefined?event.from:event.acted));
  }
  function sites(view, n) {
    if (!n) return [];
    const [j,pc]=n.id.split(':');
    const pos=Number(pc.slice(1));
    const objects=view.manifest.objects.filter(o=>o.job===+j && o.step===pos);
    const receipts=(view.manifest.object_receipts||[]).filter(o=>o.job===+j && o.step===pos);
    const vars=Object.entries(view.manifest.variables).filter(([,v])=>v.source===n.source).map(([k])=>k);
    return [...objects.map(o=>o.id),...receipts.flatMap(r=>[r.received+'_pr_restored',r.received]),
      'pc_j'+j, 'outcome_j'+j+'_'+pc,...vars];
  }
  function step(view,n) {
    if (!n || !/^s\d+$/.test(n.state)) return null;
    return view.manifest.ir.jobs[Number(n.id.split(':')[0])].steps[Number(n.state.slice(1))];
  }
  const ops={Upload:'保存', Download:'復元', Checkout:'チェックアウト',Cache:'Cache', Program:'コマンド',Opaque:'未知の処理'};
  function describe(view,s) {
    if (!s) return ['経路なし',''];
    const e=s.event;
    if (!e) return ['初期状態','各ジョブが開始する前の状態です．'];
    if (e.job==null) return ['待機',e.label];
    const n=node(view,e), st=step(view,n), j=view.jobs[e.job];
    const op=st?.operations?.[0];
    const pc=s.values[j.pc||'pc_j'+e.job];
    if (e.kind==='unresolved') return ['位置未確定',e.label];
    if (e.kind==='control' && e.from.endsWith(':waiting')) {
      return [pc==='skipped'?'ジョブ省略':pc==='waiting'?'開始待ち':pc==='cancelled'?'取消し':'ジョブ開始',e.label];
    }
    const operation=ops[op?.kind] || op?.kind || (e.kind==='post'?'終了処理':'状態更新');
    if (e.kind==='skipped') return [operation+'を省略','実行条件が成立せず，ステップをスキップしました．'];
    if (e.kind==='failure') return [operation+'に失敗',e.label];
    if (e.kind==='pending') return ['処理中',e.label];
    const changes=Object.entries(s.changes);
    const stored=view.manifest.objects.find(o=>s.changes[o.id]==='TRUE');
    if (stored) return [stored.cache?'Cache 保存':'成果物を保存',stored.name+' を '+stored.id+' として保存しました．'];
    const taken=(view.manifest.object_receipts||[]).filter(r=>s.changes[r.received]==='TRUE');
    if (taken.length) {
      const detail=taken.map(r=>r.object+' → '+r.destination).join('，');
      return ['成果物を復元',detail+(s.changes.pr_artifact_boundary==='TRUE'?'．この遷移で権限差を伴う復元が成立しました．':'')];
    }
    const file=changes.find(([k,v])=>/^file_j\d+_v[0-9a-f]+$/.test(k)&&v==='TRUE');
    if (file) return ['ファイル生成',decode(file[0].split('_').at(-1))+' が作業領域に現れました．'];
    return [operation,e.label];
  }
  function keys(view, s, first) {
    const changes=s?.changes||{};
    const primary = first ? ['pc_j0'] : ['pr_artifact_boundary',
      ...Object.keys(changes).filter(k=>/^object_\d+$/.test(k)),
      ...Object.keys(changes).filter(k=>/^object_receipt_\d+$|^file_j\d+_v[0-9a-f]+$/.test(k)),
      'pc_j'+s?.event?.job];
    return [...new Set([...primary.filter(k=>k in changes),...Object.keys(changes)])];
  }
  function verified(result) {
    return !!(result && ['verify','completion'].includes(result.kind) &&
      ['completed-within-finite-model','completed-with-unknown-coverage'].includes(result.status) &&
      result.command_exit_code===0 && result.initial_states_nonempty===true &&
      result.ctl_initial_states_nonempty===true && result.properties?.length===1 &&
      typeof result.properties[0].value==='boolean');
  }
  return {index,decode,sites,step,node,describe,keys,verified};
})();
if (typeof module!=='undefined') module.exports=Rules;
