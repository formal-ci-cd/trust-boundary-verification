// レビュー `outputs/expected-current-868d17b/implementation-r1-review.json` の独立7検査
// （レビュー原本: `outputs/expected-current-868d17b/r1-codex-review/probes.rs`）を、内容を変えず
// 恒久検査へ移したもの。`tests/regression.rs` で `#[rustfmt::skip]` の module として登録し、
// レビュー原本の書式のまま追跡できるようにする（crate 直下の `#![rustfmt::skip]` は stable で
// 使えないため、module 側の skip を使う）。
// 2026-12-06 の追記: 出力先を親ディレクトリ直下の固定 `case-N` から、実行ごとに一意な
// `run-<pid>-<epoch-nanos>-<連番>/case-N` へ変更した（同じ親を再利用した再実行で残骸と衝突し、
// `File exists (os error 17)` で落ちるため）。検査内容・期待値はレビュー原本のまま。既存出力は
// 削除も上書きもしない。`CODEX_PROBE_OUT` は親ディレクトリとして据え置く。一意名は PID だけに
// 依存せず、`create_dir`（既存なら失敗）で連番を巻いて衝突を避ける。
use std::{fs,path::PathBuf,sync::{atomic::{AtomicUsize,Ordering},OnceLock}};
use workflow_smv::{compiler,parser,ir::Restrictions,shell::{self,FailFast},verification};
static NEXT:AtomicUsize=AtomicUsize::new(0);
static RUN:OnceLock<PathBuf>=OnceLock::new();
/// 実行ごとに一意な出力先を作る。親は `CODEX_PROBE_OUT`（既定 `/tmp/r1-codex`）で、既存 dir には
/// 一切書き込まない。名前は PID と epoch ナノ秒を合わせ、`create_dir` が AlreadyExists を返せば
/// 連番を上げて取り直す（PID 単独や時刻単独の衝突を避ける）。
fn run_root()->&'static PathBuf{RUN.get_or_init(||{let base=std::env::var("CODEX_PROBE_OUT").unwrap_or_else(|_|"/tmp/r1-codex".into());fs::create_dir_all(&base).unwrap();let pid=std::process::id();let nanos=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();let mut seq=0u32;loop{let dir=PathBuf::from(&base).join(format!("run-{pid}-{nanos}-{seq}"));match fs::create_dir(&dir){Ok(())=>return dir,Err(e)if e.kind()==std::io::ErrorKind::AlreadyExists=>seq+=1,Err(e)=>panic!("出力先 {dir:?} を作れない: {e}"),}}})}
fn compile(body0:&str,body1:&str,open:bool)->(compiler::Compiled,PathBuf){
 let root=run_root().join(format!("case-{}",NEXT.fetch_add(1,Ordering::SeqCst)));fs::create_dir(&root).unwrap();
 let block=|s:&str|s.lines().map(|l|format!("          {l}\n")).collect::<String>();
 let yaml=format!("on: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: |\n{}      - run: |\n{}",block(body0),block(body1));let p=root.join("input.yml");fs::write(&p,yaml).unwrap();
 let restrictions=Restrictions{trace_uses:true,operation_outcome:if open{None}else{Some(true)},..Default::default()};let c=compiler::compile(parser::parse_workflows(&[p]).unwrap(),restrictions).unwrap();fs::write(root.join("model.smv"),&c.smv).unwrap();fs::write(root.join("map.json"),serde_json::to_vec_pretty(&c.manifest).unwrap()).unwrap();(c,root)
}
fn read_sites(c:&compiler::Compiled)->Vec<&compiler::UseSite>{c.manifest.use_sites.iter().filter(|s|s.content_flag.is_some()).collect()}
fn file(path:&str)->String{format!("file_j0_{}",workflow_smv::smv::atom(path))}
fn ios(c:&compiler::Compiled)->Vec<(String,usize,usize)>{let re=regex::Regex::new(r"(?m)^  (shell_io_success_j0_s(\d+)_(\d+)) : boolean;").unwrap();let mut v:Vec<_>=re.captures_iter(&c.smv).map(|x|(x[1].to_owned(),x[2].parse().unwrap(),x[3].parse().unwrap())).collect();v.sort_by_key(|x|x.2);v}
fn fixed_io(c:&compiler::Compiled,failed:&str)->String{let mut s=c.smv.clone();s.push_str("\nTRANS operation_success = TRUE\nTRANS cancel_job = 0\n");for (name,_,_) in ios(c){s.push_str(&format!("TRANS {name} = {}\n",if name==failed{"FALSE"}else{"TRUE"}));}s}
fn reachable(model:&str,root:&std::path::Path,expr:&str)->bool{let n=NEXT.fetch_add(1,Ordering::SeqCst);let p=root.join(format!("query-{n}.smv"));let l=root.join(format!("query-{n}.log"));fs::write(&p,format!("{model}\nCTLSPEC NAME codex_probe := AG !({expr});\n")).unwrap();let result=verification::verify(&p,&l,120).unwrap();let log=fs::read_to_string(l).unwrap();assert_eq!(result.exit_code,Some(0),"{log}");assert_eq!(result.initial_states_nonempty,Some(true),"{log}");assert!(log.contains("No deadlock state exists"),"{log}");let norm=|s:&str|s.chars().filter(|x|!x.is_whitespace()&&*x!='('&&*x!=')').collect::<String>();let wanted=norm(&format!("AG !({expr})"));let got:Vec<_>=result.properties.iter().filter(|p|norm(&p.expression)==wanted).collect();assert_eq!(got.len(),1,"{log}");!got[0].value}
#[test]fn redirection_suffix_must_not_rewrite_operand_filename(){let s="cat file2>/dev/null || true";let p=shell::parse_with(s,FailFast::Enabled);assert!(p.is_err(),"承認したstderr形ではない末尾を除去し，別pathへ書換えた: {p:?}");}
#[test]fn descriptor_twelve_is_not_descriptor_two(){let p=shell::parse_with("cat a 12>/dev/null || true",FailFast::Enabled);assert!(p.is_err(),"fd12の一部を除去して架空の引数1を作った: {p:?}");}
#[test]fn chain_at_branch_end_is_not_at_whole_script_end(){let s="if [ \"x\" = \"x\" ]; then\nmkdir -p d && echo \"A\" > d/a\nfi\necho \"after\" > after\n";let p=shell::parse_with(s,FailFast::Enabled);assert!(p.is_err(),"fiの後にcommandがあるがchain末尾と誤認して受理: {p:?}");}
#[test]fn supported_forms_and_top_level_rejection_are_preserved(){assert!(shell::parse_with("mkdir -p d && echo \"A\" > d/a",FailFast::Enabled).is_ok());assert!(shell::parse_with("cat d/a d/b 2>/dev/null || true",FailFast::Enabled).is_ok());assert!(shell::parse_with("mkdir -p d && echo \"A\" > d/a\necho \"after\" > after",FailFast::Enabled).is_err());}
#[test]fn suppressed_read_failure_does_not_stop_other_path_or_tail(){let(c,r)=compile("mkdir -p d && echo \"A\" > d/a && echo \"B\" > d/b","cat d/a d/b 2>/dev/null || true\necho \"tail\" > tail",true);let sites=read_sites(&c);assert_eq!(sites.len(),2);let io:Vec<_>=ios(&c).into_iter().filter(|x|x.1==1).collect();assert_eq!(io.len(),3);let model=fixed_io(&c,&io[0].0);let a=sites[0].content_flag.as_ref().unwrap();let b=sites[1].content_flag.as_ref().unwrap();assert!(reachable(&model,&r,&format!("{} & !{a} & {b} & !had_failure_j0",file("/workspace/tail"))));assert!(!reachable(&model,&r,a));}
#[test]fn missing_first_path_does_not_stop_existing_second_path(){let(c,r)=compile("mkdir -p d && echo \"B\" > d/b","cat d/a d/b 2>/dev/null || true\necho \"tail\" > tail",false);let sites=read_sites(&c);assert_eq!(sites.len(),2);let a=sites[0].content_flag.as_ref().unwrap();let b=sites[1].content_flag.as_ref().unwrap();assert!(reachable(&c.smv,&r,&format!("{} & !{a} & {b} & !had_failure_j0",file("/workspace/tail"))));assert!(!reachable(&c.smv,&r,a));}
#[test]fn failed_last_chain_element_preserves_prefix_and_skips_tail(){let(c,r)=compile("mkdir -p d && echo \"A\" > d/a && echo \"B\" > d/b","echo \"tail\" > tail",true);let io:Vec<_>=ios(&c).into_iter().filter(|x|x.1==0).collect();assert_eq!(io.len(),3);let model=fixed_io(&c,&io[2].0);assert!(reachable(&model,&r,&format!("{} & !{} & had_failure_j0",file("/workspace/d/a"),file("/workspace/d/b"))));assert!(!reachable(&model,&r,&file("/workspace/tail")));}
