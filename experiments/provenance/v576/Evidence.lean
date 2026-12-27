import Reference
open Reference Monitor
namespace Evidence
set_option maxHeartbeats 4000000

def here (cfg : Config) (c : Control) (k : Nat) (j : Job) (op : Cmd) :=
  c.jobs[k]? = some j ∧ ∃ code, cfg.jobs[k]? = some code ∧
    code[j.outcomes.length]? = some op ∧ op.skip = false ∧ (failed j = true → op.always = true)

theorem fetch {cfg : Config} {c u : Control} {k : Nat} {r : Route}
   (h : (u,some r) ∈ step cfg c k) :
   cfg.fetchAllowed = true ∧ ∃ j op o, here cfg c k j op ∧ op.kind = .fetch ∧
     o ∈ c.live ∧ o.name = op.name ∧ (o.site, op.site) = r := by
  simp only [step, Id.run, pure, bind] at h
  repeat' first | (solve | simp at h) | (split at h)
  simp at h
  rename_i j _ _ code _ _ _ _ op _ enabled _ isFetch can _ obj lookup
  simp at can enabled
  exact ⟨can,j,op,obj,⟨by assumption,code,by assumption,by assumption,enabled.1,
    enabled.2⟩,isFetch,
    List.mem_of_find?_eq_some lookup,by have z := List.find?_some lookup; exact beq_iff_eq.mp z,h.2.symm⟩

theorem fresh {cfg : Config} {c u : Control} {k : Nat} {e : Option Route} {o : Obj}
   (h : (u,e) ∈ step cfg c k) (after : o ∈ u.live) (before : o ∉ c.live) :
   ∃ j op, here cfg c k j op ∧ op.kind = .save ∧ (op.path,o.value) ∈ j.files ∧
     (o.site,o.path,o.name) = (op.site,op.path,op.name) ∧ ¬ ∃ old ∈ c.live, old.name = op.name := by
  simp only [step, Id.run, pure, bind] at h
  repeat' first | (solve | simp at h) | (split at h)
  all_goals
    simp only [List.mem_append,List.mem_cons,List.not_mem_nil,or_false,Prod.mk.injEq,List.mem_map] at h
    first | (obtain ⟨x,m,d,i⟩ := h; subst u) | (rcases h with ⟨d,i⟩ | ⟨d,i⟩ <;> subst u) | (obtain ⟨d,i⟩ := h; subst u)
  all_goals try exact (before after).elim
  all_goals try exact (before (List.mem_filter.mp after).1).elim
  all_goals try
    rename_i keep
    rw [keep.1] at after
    exact (before after).elim
  rename_i j _ _ code _ _ _ _ op _ enabled _ isSave _ file lookup _ vacant
  simp at enabled
  have found := List.find?_some lookup
  have path : file.1 = op.path := beq_iff_eq.mp found
  simp only [List.mem_cons] at after
  obtain eq | impossible := after
  · subst o
    refine ⟨j,op,⟨by assumption,code,by assumption,by assumption,enabled⟩,isSave,?_,rfl,?_⟩
    · rw [← path]
      exact List.mem_of_find?_eq_some lookup
    · simpa using vacant
  · exact (before impossible).elim

abbrev Node := Control × Log
def start (cfg : Config) : Node := ((semantics cfg).start,[])
def edge (cfg : Config) (a b : Node) := b ∈ successors (semantics cfg) a

inductive Walk (cfg : Config) (a : Node) : Node → Prop
  | nil : Walk cfg a a
  | snoc {b t} : Walk cfg a b → edge cfg b t → Walk cfg a t

-- Each witness is a single concatenable path from the designated empty initial state.
def saved (cfg : Config) (o : Obj) (t : Node) :=
  ∃ a b, Walk cfg (start cfg) a ∧ edge cfg a b ∧ Walk cfg b t ∧
    o ∉ a.1.live ∧ o ∈ b.1.live ∧
    ∃ k j op, here cfg a.1 k j op ∧ op.kind = .save ∧ (op.path,o.value) ∈ j.files ∧
      (o.site,o.path,o.name) = (op.site,op.path,op.name)

def delivered (cfg : Config) (r : Route) (t : Node) :=
  ∃ a b o, saved cfg o a ∧ edge cfg a b ∧ Walk cfg b t ∧ cfg.fetchAllowed = true ∧
    o ∈ a.1.live ∧ b.2 = r :: a.2 ∧
    ∃ k j op, here cfg a.1 k j op ∧ op.kind = .fetch ∧ o.name = op.name ∧ (o.site,op.site) = r

theorem invariant {cfg : Config} {t : Node} (p : Walk cfg (start cfg) t) :
    (∀ o ∈ t.1.live, saved cfg o t) ∧ (∀ r ∈ t.2, delivered cfg r t) := by
  induction p with
  | nil => simp [start, semantics]
  | @snoc s t prefixPath hop ih =>
    have tr : ∃ ev, (t.1,ev) ∈ (semantics cfg).moves s.1 ∧ t.2 = record s.2 ev := by
      obtain ⟨⟨u,ev⟩,mem,eq⟩ := List.mem_map.mp hop
      rw [← eq]
      exact ⟨ev,mem,rfl⟩
    obtain ⟨ev,mem,eq⟩ := tr
    change (t.1,ev) ∈ (s.1,none) :: (List.range s.1.jobs.length).flatMap (step cfg s.1) at mem
    constructor
    · intro o alive
      by_cases prior : o ∈ s.1.live
      · obtain ⟨a,b,x,y,z,facts⟩ := ih.1 o prior
        exact ⟨a,b,x,y,.snoc z hop,facts⟩
      · rcases List.mem_cons.mp mem with idle | action
        · have same : t.1 = s.1 := (Prod.mk.inj idle).1
          exact (prior (same ▸ alive)).elim
        obtain ⟨k,_,taken⟩ := List.mem_flatMap.mp action
        obtain ⟨j,op,atPC,kind,file,id,_⟩ := fresh taken alive prior
        exact ⟨s,t,prefixPath,hop,.nil,prior,alive,k,j,op,atPC,kind,file,id⟩
    · intro r present
      by_cases prior : r ∈ s.2
      · obtain ⟨a,b,o,x,y,z,facts⟩ := ih.2 r prior
        exact ⟨a,b,o,x,y,.snoc z hop,facts⟩
      · have event : ev = some r := by
          rw [eq] at present
          cases ev with
          | none => exact (prior present).elim
          | some x =>
            have equal := (List.mem_cons.mp present).resolve_right prior
            exact congrArg some equal.symm
        subst ev
        rcases List.mem_cons.mp mem with idle | action
        · simp at idle
        obtain ⟨k,_,taken⟩ := List.mem_flatMap.mp action
        obtain ⟨allowed,j,op,o,atPC,kind,live,name,id⟩ := fetch taken
        exact ⟨s,t,o,ih.1 o live,hop,.nil,allowed,live,eq,k,j,op,atPC,kind,name,id⟩

theorem boundary_path {cfg : Config} {t : Node} (p : Walk cfg (start cfg) t)
    (bad : violationBit cfg t.2 = true) :
    ∃ r, delivered cfg r t ∧ crossing (policy cfg) r = true := by
  obtain ⟨r,mem,rights⟩ := (visible cfg t.2).mp bad
  exact ⟨r,(invariant p).2 r mem,rights⟩

#print axioms fetch
#print axioms fresh
#print axioms invariant
#print axioms boundary_path
end Evidence
