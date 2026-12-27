import Closure
import Evidence
open Transfer Monitor Reference Evidence

namespace EndToEnd

-- Carry the stable choice along every edge: no switching between heads during a run.
def union {I Q A : Type} (systems : I → Machine Q A) : Machine (I × Q) A where
  initial s := (systems s.1).initial s.2
  step s t := s.1 = t.1 ∧ (systems s.1).step s.2 t.2
  sees s a := (systems s.1).sees s.2 a

theorem disjoint {I Q T A : Type} {m : I → Machine Q A} {n : I → Machine T A}
    {rel : I → Q → T → Prop} (b : ∀ i, Bisim (m i) (n i) (rel i)) :
    Bisim (union m) (union n) (fun s t => s.1 = t.1 ∧ rel s.1 s.2 t.2) := by
  refine ⟨⟨?_,?_⟩,⟨?_,?_⟩,?_⟩
  · rintro ⟨i,s⟩ init
    obtain ⟨t,h,r⟩ := (b i).left.start s init
    exact ⟨(i,t),h,rfl,r⟩
  · rintro ⟨i,s⟩ ⟨j,t⟩ ⟨k,u⟩ ⟨ij,r⟩ ⟨ik,e⟩
    change i = j at ij
    change i = k at ik
    subst j k
    obtain ⟨v,f,h⟩ := (b i).left.move r e
    exact ⟨(i,v),⟨rfl,f⟩,rfl,h⟩
  · rintro ⟨i,t⟩ init
    obtain ⟨s,h,r⟩ := (b i).right.start t init
    exact ⟨(i,s),h,rfl,r⟩
  · rintro ⟨j,t⟩ ⟨i,s⟩ ⟨k,v⟩ ⟨ij,r⟩ ⟨jk,e⟩
    change i = j at ij
    change j = k at jk
    subst j k
    obtain ⟨u,f,h⟩ := (b i).right.move r e
    exact ⟨(i,u),⟨rfl,f⟩,rfl,h⟩
  · rintro ⟨i,s⟩ ⟨j,t⟩ ⟨ij,r⟩ a
    change i = j at ij
    subst j
    exact (b i).labels r a

theorem multi {I S A : Type} {cfg : I → Config} {rows : I → Closure.Table}
    {obs : I → Node → A → Prop} {m : Machine S A} {P : S → I × Nat → Prop}
    (ok : ∀ i, Closure.check (cfg i) (rows i) = true)
    (checks : Certificate.Local m (union (fun i => Closure.graph (rows i) (obs i))) P)
    (f : Formula A) :
    valid (union (fun i => Closure.source (cfg i) (obs i))) f ↔ valid m f :=
  (valid_iff (disjoint (fun i => Closure.table_correct (ok i) (obs i))) f).trans
    (Certificate.all_ctl checks f).symm

theorem path {cfg : Config} {s : Node} (p : Walk cfg (start cfg) s)
    (u : Until (edge cfg) (fun _ => True) (fun x => violationBit cfg x.2 = true) s) :
    ∃ t r, Walk cfg (start cfg) t ∧ delivered cfg r t ∧ crossing (policy cfg) r = true := by
  induction u with
  | now endState =>
    obtain ⟨r,event,bad⟩ := boundary_path p endState
    exact ⟨_,r,p,event,bad⟩
  | later _ one _ ih => exact ih (.snoc p one)

/-- A failed safety property on a validated compiled system entails an actual ordered
    save and receipt in the restricted operational semantics, with the same route. -/
theorem counterexample {S : Type} {m : Machine S Unit} {cfg : Config}
    {rows : Closure.Table} {P : S → Nat → Prop}
    (ok : Closure.check cfg rows = true)
    (checks : Certificate.Local m (Closure.graph rows (Closure.boundary cfg)) P)
    (bad : ¬ valid m (never ())) :
    ∃ t r, Walk cfg (start cfg) t ∧ delivered cfg r t ∧ crossing (policy cfg) r = true := by
  apply Classical.byContradiction
  intro without
  apply bad
  apply (Closure.main_property ok checks).mp
  intro s init u
  change s = start cfg at init
  subst s
  exact without (path .nil u)

#print axioms disjoint
#print axioms multi
#print axioms counterexample
end EndToEnd
