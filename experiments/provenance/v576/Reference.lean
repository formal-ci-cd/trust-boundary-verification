import Monitor
import Lean.Data.Json
open Lean Monitor
namespace Reference

-- The input is checked by the independent frontend. No expression or action is run.
inductive Kind | write | save | fetch | read | noop
  deriving FromJson, ToJson, DecidableEq, Repr

structure Cmd where
  kind : Kind
  path : String
  name : String
  value : String
  site : Nat
  skip : Bool
  always : Bool
  replace : Bool
  tolerate : Bool
  required : Bool
  deriving FromJson, ToJson, Repr

structure Config where
  jobs : List (List Cmd)
  onSuccess : List Bool
  onFailure : List Bool
  senderWrite : List Bool
  receiverWrite : Bool
  externalPR : Bool
  fetchAllowed : Bool
  forceDelete : Bool
  deriving FromJson, ToJson, Repr

structure Job where
  phase : String := "waiting"
  outcomes : List String := []
  files : List (String × String) := []
  deriving ToJson, BEq, DecidableEq, Repr

structure Obj where
  site : Nat
  name : String
  path : String
  value : String
  deriving ToJson, BEq, DecidableEq, Repr

structure Control where
  jobs : List Job
  live : List Obj := []
  deriving ToJson, BEq, DecidableEq, Repr

def failed (j : Job) := j.outcomes.contains "failure"
def ended (j : Job) := ["done","failed","skipped"].contains j.phase

def writeFile (j : Job) (path value : String) : Job :=
  {j with files := (path,value) :: j.files.filter (fun f => f.1 != path)}

def finish (j : Job) (n : Nat) (result : String) : Job :=
  let updated := {j with outcomes := j.outcomes ++ [result]}
  let phase := if updated.outcomes.length < n then "running"
               else if failed updated then "failed" else "done"
  {updated with phase}

abbrev Move := Control × Option Route

def step (cfg : Config) (c : Control) (i : Nat) : List Move := Id.run do
  let some j := c.jobs[i]? | return []
  let some code := cfg.jobs[i]? | return []
  let change := fun (k : Job) (inventory : List Obj) (ev : Option Route) =>
    ({c with jobs := c.jobs.set i k, live := inventory}, ev)
  let update := fun k => change k c.live none
  if j.phase == "waiting" then
    let mut choices := [true]
    if i+1 == cfg.jobs.length then
      let parents := c.jobs.take i
      if !parents.all ended then return []
      choices := if parents.any failed then cfg.onFailure else cfg.onSuccess
    return choices.map (fun on => update {j with phase := if on then "running" else "skipped"})
  if ended j then return []
  let some op := code[j.outcomes.length]? | return []
  let result := fun status => update (finish j code.length status)
  let error := result (if op.tolerate then "tolerated" else "failure")
  if op.skip || (failed j && !op.always) then return [result "skipped"]
  match op.kind with
  | .noop => return [result "success"]
  | .write => return [update (finish (writeFile j op.path op.value) code.length "success")]
  | .read => return [if j.files.any (fun f => f.1 == op.path) then result "success" else error]
  | .save =>
    let some file := j.files.find? (fun f => f.1 == op.path)
      | return [if op.required then error else result "success"]
    let occupied := c.live.any (fun o => o.name == op.name)
    if op.replace && j.phase != "creating" then
      let pending := {j with phase := "creating"}
      let erased := c.live.filter (fun o => o.name != op.name)
      return [change pending erased none] ++
        (if occupied && !cfg.forceDelete then [update pending] else [])
    if occupied then return [error]
    let fresh : Obj := ⟨op.site,op.name,op.path,file.2⟩
    return [change (finish j code.length "success") (fresh :: c.live) none]
  | .fetch =>
    if !cfg.fetchAllowed then return [error]
    let some obj := c.live.find? (fun o => o.name == op.name) | return [error]
    let dest := writeFile j (op.path ++ "/" ++ obj.path) obj.value
    return [change (finish dest code.length "success") c.live (some (obj.site,op.site))]

def policy (cfg : Config) : Policy :=
  ⟨cfg.externalPR,fun i => cfg.senderWrite[i]?.getD false,fun _ => cfg.receiverWrite⟩

def semantics (cfg : Config) : Program Control (Control → Prop) where
  start := ⟨List.replicate cfg.jobs.length {},[]⟩
  moves c := (c,none) :: (List.range c.jobs.length).flatMap (step cfg c)
  observe c test := test c
  policy := policy cfg

theorem receipt_ctl (cfg : Config) (f : Transfer.Formula (Label (Control → Prop))) :
    Transfer.valid (history (semantics cfg)) f ↔ Transfer.valid (compiled (semantics cfg)) f :=
  Monitor.ctl _ _

def violationBit (cfg : Config) (log : Log) := log.any (crossing (policy cfg))

theorem visible (cfg : Config) (log : Log) :
    violationBit cfg log = true ↔ violation (policy cfg) log := by
  exact List.any_eq_true

#print axioms receipt_ctl
#print axioms visible
end Reference
