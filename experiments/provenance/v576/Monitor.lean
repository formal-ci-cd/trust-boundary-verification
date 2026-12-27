import Transfer
open Transfer

/- The operational semantics emits at most one restoration at a time.
   No information about the order of old receipts may influence a control step. -/
namespace Monitor

abbrev Route := Nat × Nat -- (save generation, receiving site)
abbrev Log := List Route
abbrev Bits := Route → Bool

structure Policy where
  externalPR : Bool
  sourceWrite : Nat → Bool
  receiverWrite : Nat → Bool

def crossing (p : Policy) (r : Route) : Bool :=
  p.externalPR && !p.sourceWrite r.1 && p.receiverWrite r.2

-- This log contains only transfers actually performed from untrusted generations.
def record (l : Log) (ev : Option Route) : Log :=
  match ev with
  | none => l
  | some r => r :: l

def latch (h : Bits) (ev : Option Route) : Bits :=
  fun r => h r || decide (ev = some r)

def agrees (l : Log) (h : Bits) := ∀ r, r ∈ l ↔ h r = true

theorem next_agrees {l h} (a : agrees l h) (ev : Option Route) :
    agrees (record l ev) (latch h ev) := by
  intro r
  cases ev with
  | none => simpa [record, latch] using a r
  | some t => simp only [record, latch, List.mem_cons, a r, Bool.or_eq_true, decide_eq_true_eq, Option.some.injEq]
              rw [eq_comm (a := t) (b := r), or_comm]

def violation (p : Policy) (l : Log) := ∃ r ∈ l, crossing p r = true

def flag (p : Policy) (h : Bits) :=
  ∃ i j, (p.externalPR && h (i,j) && !p.sourceWrite i && p.receiverWrite j) = true

theorem same_route {l h} (a : agrees l h) (p : Policy) : violation p l ↔ flag p h := by
  simp only [violation, flag, crossing, Bool.and_eq_true]
  constructor
  · rintro ⟨⟨i,j⟩,mem,⟨f,s⟩,w⟩
    exact ⟨i,j,⟨⟨f,(a _).mp mem⟩,s⟩,w⟩
  · rintro ⟨i,j,⟨⟨f,mem⟩,s⟩,w⟩
    exact ⟨(i,j),(a _).mpr mem,⟨f,s⟩,w⟩

variable {C A : Type}
structure Program (C A : Type) where
  start : C
  moves : C → List (C × Option Route)
  observe : C → A → Prop
  policy : Policy

inductive Label (A : Type)
  | control (a : A)
  | received (r : Route)
  | boundary

def successors (p : Program C A) (s : C × Log) : List (C × Log) :=
  (p.moves s.1).map fun z => (z.1, record s.2 z.2)

def history (p : Program C A) : Machine (C × Log) (Label A) where
  initial s := s = (p.start, [])
  step s u := u ∈ successors p s
  sees s
    | .control a => p.observe s.1 a
    | .received r => r ∈ s.2
    | .boundary => violation p.policy s.2

def compiled (p : Program C A) : Machine (C × Bits) (Label A) where
  initial s := s = (p.start, fun _ => false)
  step s u := ∃ e, (u.1,e) ∈ p.moves s.1 ∧ u.2 = latch s.2 e
  sees s
    | .control a => p.observe s.1 a
    | .received r => s.2 r = true
    | .boundary => flag p.policy s.2

def related (s : C × Log) (t : C × Bits) := s.1 = t.1 ∧ agrees s.2 t.2

theorem translation (p : Program C A) : Bisim (history p) (compiled p) related := by
  have zero : agrees [] (fun _ => false) := by simp [agrees]
  refine ⟨⟨?_,?_⟩,⟨?_,?_⟩,?_⟩
  · intro s hs
    change s = (p.start, []) at hs
    exact ⟨(p.start,fun _ => false),rfl,by rw [hs]; exact ⟨rfl,zero⟩⟩
  · intro s t u h edge
    obtain ⟨⟨v,e⟩,mem,rfl⟩ := List.mem_map.mp edge
    rw [h.1] at mem
    exact ⟨(v,latch t.2 e),⟨e,mem,rfl⟩,rfl,next_agrees h.2 e⟩
  · intro t ht
    change t = (p.start, fun _ => false) at ht
    exact ⟨(p.start,[]),rfl,by rw [ht]; exact ⟨rfl,zero⟩⟩
  · intro t s v h edge
    obtain ⟨e,mem,eq⟩ := edge
    rw [← h.1] at mem
    refine ⟨(v.1,record s.2 e),List.mem_map.mpr ⟨(v.1,e),mem,rfl⟩,rfl,?_⟩
    rw [eq]
    exact next_agrees h.2 e
  · intro s t h a
    cases a with
    | control k => exact iff_of_eq (congrArg (fun c => p.observe c k) h.1)
    | received r => exact h.2 r
    | boundary => exact same_route h.2 p.policy

theorem ctl (p : Program C A) (f : Formula (Label A)) :
    valid (history p) f ↔ valid (compiled p) f := valid_iff (translation p) f

#print axioms next_agrees
#print axioms same_route
#print axioms translation
#print axioms ctl
end Monitor
