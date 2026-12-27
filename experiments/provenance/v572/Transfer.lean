import Std

/- No service model, compiler, or solver result is assumed correct here.
   The premises of the preservation theorem are proof obligations. -/
namespace Transfer

structure Machine (S L : Type) where
  initial : S → Prop
  step : S → S → Prop
  sees : S → L → Prop

variable {S T L : Type} {m : Machine S L} {n : Machine T L} {R : S → T → Prop}

structure Forward (m : Machine S L) (n : Machine T L) (R : S → T → Prop) : Prop where
  start : ∀ s, m.initial s → ∃ t, n.initial t ∧ R s t
  move : ∀ {s t s'}, R s t → m.step s s' → ∃ t', n.step t t' ∧ R s' t'

structure Bisim (m : Machine S L) (n : Machine T L) (R : S → T → Prop) : Prop where
  left : Forward m n R
  right : Forward n m (fun t s => R s t)
  labels : ∀ {s t}, R s t → ∀ a, m.sees s a ↔ n.sees t a

theorem Bisim.flip (h : Bisim m n R) : Bisim n m (fun t s => R s t) :=
  ⟨h.right, h.left, fun r a => (h.labels r a).symm⟩

inductive Until (step : S → S → Prop) (p q : S → Prop) : S → Prop
  | now {s} : q s → Until step p q s
  | later {s s'} : p s → step s s' → Until step p q s' → Until step p q s

def Forever (step : S → S → Prop) (p : S → Prop) (s : S) : Prop :=
  ∃ path : Nat → S, path 0 = s ∧ (∀ i, step (path i) (path (i+1))) ∧ ∀ i, p (path i)

theorem liftUntil (h : Forward m n R) {p q : S → Prop} {a b : T → Prop}
    (hp : ∀ {s t}, R s t → p s → a t) (hq : ∀ {s t}, R s t → q s → b t)
    {s t} (r : R s t) (u : Until m.step p q s) : Until n.step a b t := by
  induction u generalizing t with
  | now last => exact .now (hq r last)
  | later atHere one _ ih =>
    obtain ⟨next, edge, rel⟩ := h.move r one
    exact .later (hp r atHere) edge (ih rel)

theorem liftForever (h : Forward m n R) {p : S → Prop} {q : T → Prop}
    (hp : ∀ {s t}, R s t → p s → q t)
    {s t} (r : R s t) (u : Forever m.step p s) : Forever n.step q t := by
  obtain ⟨path, rfl, edges, ps⟩ := u
  have advance (i : Nat) (y : {v // R (path i) v}) : ∃ z : {v // R (path (i+1)) v}, n.step y.val z.val := by
    obtain ⟨z, edge, rel⟩ := h.move y.property (edges i)
    exact ⟨⟨z,rel⟩,edge⟩
  let f : (i : Nat) → {v // R (path i) v} :=
    Nat.rec (motive := fun i => {v // R (path i) v}) ⟨t,r⟩ (fun i y => Classical.choose (advance i y))
  refine ⟨fun i => (f i).val, ?_,
    fun i => Classical.choose_spec (advance i (f i)), fun i => hp (f i).property (ps i)⟩
  have hz : f 0 = ⟨t,r⟩ := by rfl
  exact congrArg Subtype.val hz

inductive Formula (L : Type)
  | top
  | atom (a : L)
  | neg (p : Formula L)
  | both (p q : Formula L)
  | ex (p : Formula L)
  | eu (p q : Formula L)
  | eg (p : Formula L)

def holds (m : Machine S L) : Formula L → S → Prop
  | .top, _ => True
  | .atom a, s => m.sees s a
  | .neg p, s => ¬ holds m p s
  | .both p q, s => holds m p s ∧ holds m q s
  | .ex p, s => ∃ u, m.step s u ∧ holds m p u
  | .eu p q, s => Until m.step (holds m p) (holds m q) s
  | .eg p, s => Forever m.step (holds m p) s

theorem preserve (h : Bisim m n R) (f : Formula L) {s t} (r : R s t) :
    holds m f s ↔ holds n f t := by
  induction f generalizing s t with
  | top => exact Iff.rfl
  | atom a => exact h.labels r a
  | neg _ ih => exact not_congr (ih r)
  | both _ _ ih jh => exact and_congr (ih r) (jh r)
  | ex _ ih =>
    constructor
    · rintro ⟨u,edge,sat⟩
      obtain ⟨v,d,rel⟩ := h.left.move r edge
      exact ⟨v,d,(ih rel).mp sat⟩
    · rintro ⟨v,edge,sat⟩
      obtain ⟨u,d,rel⟩ := h.right.move r edge
      exact ⟨u,d,(ih rel).mpr sat⟩
  | eu _ _ ih jh =>
    exact ⟨liftUntil h.left (fun rel => (ih rel).mp) (fun rel => (jh rel).mp) r,
      liftUntil h.right (fun rel => (ih rel).mpr) (fun rel => (jh rel).mpr) r⟩
  | eg _ ih =>
    exact ⟨liftForever h.left (fun rel => (ih rel).mp) r,
      liftForever h.right (fun rel => (ih rel).mpr) r⟩

def valid (m : Machine S L) (f : Formula L) := ∀ s, m.initial s → holds m f s

theorem valid_iff (h : Bisim m n R) (f : Formula L) : valid m f ↔ valid n f := by
  constructor
  · intro all t start
    obtain ⟨s,i,rel⟩ := h.right.start t start
    exact (preserve h f rel).mp (all s i)
  · intro all s start
    obtain ⟨t,i,rel⟩ := h.left.start s start
    exact (preserve h f rel).mpr (all t i)

def never (a : L) : Formula L := .neg (.eu .top (.atom a))

/-- If every concrete step is covered and every concrete violation remains observable,
    a proof of unreachability in the abstraction is sound in that direction alone. -/
theorem safety_of_cover (h : Forward m n R) (a : L)
    (hp : ∀ {s t}, R s t → m.sees s a → n.sees t a)
    (safe : valid n (never a)) : valid m (never a) := by
  intro s i
  obtain ⟨t,init,rel⟩ := h.start s i
  change ¬ Until m.step (fun _ => True) (fun u => m.sees u a) s
  intro path
  have contradiction := liftUntil (a := fun _ => True) (b := fun v => n.sees v a)
    h (fun _ _ => trivial) hp rel path
  exact safe t init contradiction

#print axioms preserve
#print axioms valid_iff
#print axioms safety_of_cover
end Transfer

namespace Transfer
variable {S T L : Type} {m : Machine S L} {n : Machine T L}

/-- Local obligations checked for reference positions. Outside the invariant
    'covered', projections have no obligation. No totality or fairness shortcut. -/
structure Positions (m : Machine S L) (n : Machine T L)
    (covered : S → Prop) (pos : S → T) : Prop where
  init : ∀ s, m.initial s → covered s ∧ n.initial (pos s)
  onto : ∀ i, n.initial i → ∃ s, m.initial s ∧ pos s = i
  ax : ∀ s, covered s → ∀ u, m.step s u → covered u ∧ n.step (pos s) (pos u)
  ex : ∀ s, covered s → ∀ j, n.step (pos s) j → ∃ u, m.step s u ∧ pos u = j
  labels : ∀ s, covered s → ∀ a, m.sees s a ↔ n.sees (pos s) a

variable {covered : S → Prop} {pos : S → T}

theorem from_positions (c : Positions m n covered pos) :
    Bisim m n (fun s i => covered s ∧ pos s = i) := by
  refine ⟨⟨?_,?_⟩,⟨?_,?_⟩,?_⟩
  · intro s hs
    exact ⟨pos s, (c.init s hs).2, (c.init s hs).1,rfl⟩
  · rintro s _ u ⟨d,rfl⟩ h
    exact ⟨pos u,(c.ax s d u h).2,(c.ax s d u h).1,rfl⟩
  · intro i hi
    obtain ⟨s,h,e⟩ := c.onto i hi
    exact ⟨s,h,(c.init s h).1,e⟩
  · rintro _ s j ⟨d,rfl⟩ h
    obtain ⟨u,e,y⟩ := c.ex s d j h
    exact ⟨u,e,(c.ax s d u e).1,y⟩
  · rintro s _ ⟨d,rfl⟩
    exact c.labels s d

theorem position_valid (c : Positions m n covered pos) (f : Formula L) :
    valid m f ↔ valid n f := valid_iff (from_positions c) f

#print axioms from_positions
#print axioms position_valid
end Transfer
