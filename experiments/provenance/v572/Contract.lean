import Std

/- A gate requires ALL members of a set, and tests no other fact.
   File names and families need not be finite. -/
namespace Contract

abbrev Files (α : Type) := α → Prop
abbrev Family (α : Type) := Files α → Prop
variable {α : Type} (a b : Family α)

def sub (g s : Files α) := ∀ f, g f → s f
def may (g : Files α) := ∃ s, a s ∧ sub g s
def miss (g : Files α) := ∃ s, a s ∧ ¬ sub g s
def dominates := ∀ s, a s → ∃ t, b t ∧ sub s t
def core : Files α := fun f => ∀ s, a s → s f

theorem cover_iff : (∀ g, may a g → may b g) ↔ dominates a b := by
  constructor
  · exact fun h s hs => h s ⟨s, hs, fun _ i => i⟩
  · rintro h g ⟨s,hs,gs⟩
    obtain ⟨t,ht,st⟩ := h s hs
    exact ⟨t,ht,fun f i => st f (gs f i)⟩

theorem may_iff : (∀ g, may a g ↔ may b g) ↔ dominates a b ∧ dominates b a := by
  constructor
  · exact fun h => ⟨(cover_iff a b).mp (fun g => (h g).mp),
      (cover_iff b a).mp (fun g => (h g).mpr)⟩
  · exact fun h g => ⟨(cover_iff a b).mpr h.1 g, (cover_iff b a).mpr h.2 g⟩

theorem no_miss (g : Files α) : ¬ miss a g ↔ sub g (core a) := by
  constructor
  · intro h f fg s hs
    exact Classical.byContradiction (fun z => h ⟨s,hs,fun inc => z (inc f fg)⟩)
  · rintro h ⟨s,hs,z⟩
    exact z (fun f fg => h f fg s hs)

theorem single (f : α) : ¬ miss a (fun x => x = f) ↔ core a f := by
  rw [no_miss]
  exact ⟨fun h => h f rfl, fun h x e => e.symm ▸ h⟩

theorem miss_iff : (∀ g, miss a g ↔ miss b g) ↔ ∀ f, core a f ↔ core b f := by
  constructor
  · intro h f
    exact (single a f).symm.trans ((not_congr (h _)).trans (single b f))
  · intro h g
    have eq : ¬ miss a g ↔ ¬ miss b g := by
      rw [no_miss, no_miss]
      exact ⟨fun p f fg => (h f).mp (p f fg), fun p f fg => (h f).mpr (p f fg)⟩
    exact ⟨fun u => Classical.byContradiction (fun v => eq.mpr v u),
      fun u => Classical.byContradiction (fun v => eq.mp v u)⟩

theorem both_iff :
    (∀ g, (may a g ↔ may b g) ∧ (miss a g ↔ miss b g)) ↔
    (dominates a b ∧ dominates b a) ∧ (∀ f, core a f ↔ core b f) := by
  rw [← may_iff, ← miss_iff]
  exact ⟨fun h => ⟨fun g => (h g).1, fun g => (h g).2⟩, fun h g => ⟨h.1 g,h.2 g⟩⟩

def exclusive : Family Bool := fun s => (s false ∧ ¬s true) ∨ (s true ∧ ¬s false)
def together : Family Bool := fun s => s true ∧ s false
def gate : Files Bool := fun _ => True

theorem difference : ¬ may exclusive gate ∧ may together gate := by
  constructor
  · rintro ⟨s,h,subg⟩
    cases h with
    | inl l => exact l.2 (subg true trivial)
    | inr r => exact r.2 (subg false trivial)
  · exact ⟨gate,⟨trivial,trivial⟩, fun _ h => h⟩

theorem collision {X M : Type} (compile : X → M) (truth : X → Prop) (x y : X)
    (same : compile x = compile y) (no : ¬ truth x) (yes : truth y) :
    ¬ ∃ predict : M → Prop, ∀ w, predict (compile w) ↔ truth w := by
  rintro ⟨p,correct⟩
  apply no
  apply (correct x).mp
  rw [same]
  exact (correct y).mpr yes

theorem no_exact {M : Type} (encode : Family Bool → M)
    (same : encode exclusive = encode together) :
    ¬ ∃ answer : M → Prop, ∀ d, answer (encode d) ↔ may d gate :=
  collision encode (fun d => may d gate) exclusive together same difference.1 difference.2

#print axioms both_iff
#print axioms difference
#print axioms collision
#print axioms no_exact
end Contract
