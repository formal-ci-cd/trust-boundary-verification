import Certificate
open Transfer Certificate
namespace Queries

variable {S T L : Type} {m : Machine S L} {n : Machine T L}

def implies (a b : Formula L) : Formula L := .neg (.both a (.neg b))
def ax (b : Formula L) : Formula L := .neg (.ex (.neg b))
def anyOf (p : T → Formula L) : List T → Formula L
  | [] => .neg .top
  | t :: ts => .neg (.both (.neg (p t)) (.neg (anyOf p ts)))

theorem existsOf {s : S} {p : T → Formula L} {ts : List T}
    (sat : holds m (anyOf p ts) s) : ∃ t ∈ ts, holds m (p t) s := by
  induction ts with
  | nil => exact (sat trivial).elim
  | cons t ts ih =>
    by_cases a : holds m (p t) s
    · exact ⟨t,List.mem_cons_self,a⟩
    have b : holds m (anyOf p ts) s := Classical.byContradiction (fun z => sat ⟨a,z⟩)
    obtain ⟨v,member,last⟩ := ih b
    exact ⟨v,List.mem_cons_of_mem t member,last⟩

theorem applyAt {f g : Formula L} {s : S} (prop : valid m (ag (implies f g)))
    (r : reached m s) (h : holds m f s) : holds m g s :=
  Classical.byContradiction (fun z => (ag_iff _).mp prop s r ⟨h,z⟩)

-- Each P t is the conjunction fixing all observations of a reference node.
-- roots and succ are finite adjacency lists from the checked table.
theorem certify {p : T → Formula L} {roots nodes : List T} {succ : T → List T}
    (rootDef : ∀ i, i ∈ roots ↔ n.initial i)
    (edgeDef : ∀ i j, j ∈ succ i ↔ n.step i j)
    (val : ∀ s t, reached m s → holds m (p t) s → ∀ a, m.sees s a ↔ n.sees t a)
    (start : valid m (anyOf p roots))
    (allStarts : ∀ t ∈ roots, ¬ valid m (.neg (p t)))
    (cover : valid m (ag (anyOf p nodes)))
    (only : ∀ t, valid m (ag (implies (p t) (ax (anyOf p (succ t))))))
    (each : ∀ t v, v ∈ succ t → valid m (ag (implies (p t) (.ex (p v))))) :
    Local m n (fun s t => holds m (p t) s) := by
  refine ⟨?_,?_,?_,val,?_,?_⟩
  · intro s h
    obtain ⟨i,r,x⟩ := existsOf (start s h)
    exact ⟨i,(rootDef i).mp r,x⟩
  · intro t h
    apply Classical.byContradiction
    intro none
    exact allStarts t ((rootDef t).mpr h) (fun x i xh => none ⟨x,i,xh⟩)
  · intro s r
    obtain ⟨t,_,q⟩ := existsOf ((ag_iff _).mp cover s r)
    exact ⟨t,q⟩
  · intro s t r h u move
    have a := applyAt (only t) r h
    have b : holds m (anyOf p (succ t)) u := Classical.byContradiction (fun z => a ⟨u,move,z⟩)
    obtain ⟨v,mem,w⟩ := existsOf b
    exact ⟨v,(edgeDef t v).mp mem,w⟩
  · intro s t r h v move
    exact applyAt (each t v ((edgeDef t v).mpr move)) r h

#print axioms certify
end Queries
