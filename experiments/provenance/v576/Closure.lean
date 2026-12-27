import Reference
import Certificate
open Transfer Reference Monitor

namespace Closure

abbrev Node := Control × Log
abbrev Row := Node × List Nat
abbrev Table := List Row

def matchesAt (rows : Table) (j : Nat) (t : Node) :=
  (rows[j]?).map Prod.fst = some t

def checkRow (cfg : Config) (rows : Table) (row : Row) : Bool :=
  let succ := successors (semantics cfg) row.1
  let hit := fun (j : Nat) (t : Node) => decide ((rows[j]?).map Prod.fst = some t)
  succ.all (fun t => row.2.any (fun j => hit j t)) &&
  row.2.all (fun j => succ.any (hit j))

def check (cfg : Config) (rows : Table) : Bool :=
  decide ((rows[0]?).map Prod.fst = some ((semantics cfg).start,[])) &&
  rows.all (checkRow cfg rows)

variable {A S : Type}

-- Interpret only the selected observations. Out-of-range indices cannot be reached.
def source (cfg : Config) (sees : Node → A → Prop) : Machine Node A where
  initial := (history (semantics cfg)).initial
  step := (history (semantics cfg)).step
  sees := sees

def graph (rows : Table) (sees : Node → A → Prop) : Machine Nat A where
  initial i := i = 0
  step i j := ∃ row, rows[i]? = some row ∧ j ∈ row.2
  sees i a := ∃ t, matchesAt rows i t ∧ sees t a

theorem table_correct {cfg : Config} {rows : Table} (ok : check cfg rows = true)
    (obs : Node → A → Prop) :
    Bisim (source cfg obs) (graph rows obs) (fun t i => matchesAt rows i t) := by
  simp only [check,Bool.and_eq_true] at ok
  obtain ⟨init,all⟩ := ok
  have root := of_decide_eq_true init
  have arcs := List.all_eq_true.mp all
  simp only [checkRow,Bool.and_eq_true,List.all_eq_true,List.any_eq_true,decide_eq_true_eq] at arcs
  refine ⟨⟨?_,?_⟩,⟨?_,?_⟩,?_⟩
  · intro s i
    change s = ((semantics cfg).start,[]) at i
    exact ⟨0,rfl,i.symm ▸ root⟩
  · intro s i t h st
    unfold matchesAt at h
    cases r : rows[i]? with
    | none => simp [r] at h
    | some row =>
      simp [r] at h
      subst s
      obtain ⟨j,inRow,eq⟩ := (arcs row (List.mem_of_getElem? r)).1 t st
      exact ⟨j,⟨row,r,inRow⟩,eq⟩
  · intro i h
    change i = 0 at h
    subst i
    exact ⟨_,rfl,root⟩
  · rintro i s j h ⟨row,r,mem⟩
    simp [matchesAt,r] at h
    subst s
    obtain ⟨t,move,eq⟩ := (arcs row (List.mem_of_getElem? r)).2 j mem
    exact ⟨t,move,eq⟩
  · intro s i h a
    constructor
    · exact fun p => ⟨s,h,p⟩
    · rintro ⟨t,e,p⟩
      have st : s = t := Option.some.inj (Eq.trans (Eq.symm h) e)
      subst t
      exact p

theorem validated {cfg : Config} {rows : Table} {m : Machine S A} {P : S → Nat → Prop}
    {obs : Node → A → Prop} (ok : check cfg rows = true)
    (localChecks : Certificate.Local m (graph rows obs) P) (f : Formula A) :
    valid (source cfg obs) f ↔ valid m f :=
  (valid_iff (table_correct ok obs) f).trans (Certificate.all_ctl localChecks f).symm

def boundary (cfg : Config) (s : Node) (_ : Unit) := violationBit cfg s.2 = true

theorem main_property {cfg : Config} {rows : Table} {m : Machine S Unit} {P : S → Nat → Prop}
    (ok : check cfg rows = true)
    (localChecks : Certificate.Local m (graph rows (boundary cfg)) P) :
    valid (source cfg (boundary cfg)) (never ()) ↔ valid m (never ()) :=
  validated ok localChecks _

#print axioms table_correct
#print axioms validated
#print axioms main_property
end Closure
