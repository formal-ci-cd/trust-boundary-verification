import Monitor
open Transfer

namespace Certificate
variable {S T L : Type} {m : Machine S L} {n : Machine T L}

def reached (m : Machine S L) (s : S) : Prop :=
  ∃ z, m.initial z ∧ Until m.step (fun _ => True) (fun x => x = s) z

theorem initial_reached {s} (i : m.initial s) : reached m s := ⟨s,i,.now rfl⟩

theorem closed {s u} (r : reached m s) (e : m.step s u) : reached m u := by
  obtain ⟨z,i,p⟩ := r
  refine ⟨z,i,?_⟩
  clear i
  induction p with
  | now last => subst s; exact .later trivial e (.now rfl)
  | later h edge _ ih => exact .later h edge ih

theorem occurs {z} {q : S → Prop} (p : Until m.step (fun _ => True) q z) :
    ∃ x, q x ∧ Until m.step (fun _ => True) (fun s => s = x) z := by
  induction p with
  | now last => exact ⟨_,last,.now rfl⟩
  | later h edge _ ih =>
    obtain ⟨x,r,v⟩ := ih
    exact ⟨x,r,.later h edge v⟩

def ag (f : Formula L) : Formula L := .neg (.eu .top (.neg f))

theorem ag_iff (f : Formula L) :
    valid m (ag f) ↔ ∀ s, reached m s → holds m f s := by
  constructor
  · rintro h s ⟨z,i,u⟩
    apply Classical.byContradiction
    intro no
    apply h z i
    change Until m.step (fun _ => True) (fun x => ¬ holds m f x) z
    clear i
    induction u with
    | now last => exact .now (last.symm ▸ no)
    | later hh edge _ ih => exact .later hh edge ih
  · intro h z i neg
    obtain ⟨x,hx,r⟩ := occurs (m := m) (q := fun x => ¬ holds m f x) neg
    exact hx (h x ⟨z,i,r⟩)

-- P is the valuation describing a reference position. Multiple initial positions are allowed.
structure Local (m : Machine S L) (n : Machine T L) (P : S → T → Prop) : Prop where
  initialLeft : ∀ s, m.initial s → ∃ t, n.initial t ∧ P s t
  initialRight : ∀ t, n.initial t → ∃ s, m.initial s ∧ P s t
  coverage : ∀ s, reached m s → ∃ t, P s t
  valuation : ∀ s t, reached m s → P s t → ∀ a, m.sees s a ↔ n.sees t a
  ax : ∀ s t, reached m s → P s t → ∀ u, m.step s u → ∃ v, n.step t v ∧ P u v
  ex : ∀ s t, reached m s → P s t → ∀ v, n.step t v → ∃ u, m.step s u ∧ P u v

theorem checked {P : S → T → Prop} (h : Local m n P) :
    Bisim m n (fun s t => reached m s ∧ P s t) := by
  refine ⟨⟨?_,?_⟩,⟨?_,?_⟩,?_⟩
  · intro s i
    obtain ⟨t,j,r⟩ := h.initialLeft s i
    exact ⟨t,j,initial_reached i,r⟩
  · intro s t u r e
    obtain ⟨v,f,w⟩ := h.ax s t r.1 r.2 u e
    exact ⟨v,f,closed r.1 e,w⟩
  · intro t j
    obtain ⟨s,i,r⟩ := h.initialRight t j
    exact ⟨s,i,initial_reached i,r⟩
  · intro t s v r f
    obtain ⟨u,e,w⟩ := h.ex s t r.1 r.2 v f
    exact ⟨u,e,closed r.1 e,w⟩
  · exact fun {s t} r => h.valuation s t r.1 r.2

theorem all_ctl {P : S → T → Prop} (h : Local m n P) (f : Formula L) :
    valid m f ↔ valid n f := valid_iff (checked h) f

#print axioms ag_iff
#print axioms checked
#print axioms all_ctl
end Certificate
