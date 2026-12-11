import Model

namespace SatSearch

/-- A certified machine must take a first step on every input, including
malformed words. The first tape can initially contain blank, 0, or 1. -/
private theorem first_rule (h : Certified m c) (word : List Bool) :
    ∃ r ∈ m.rules, r.source = 2 ∧ r.read.head? = some (onTape word).head := by
  obtain ⟨_, result, _⟩ := h word
  cases fuel : c * (word.length + 1) with
  | zero => rw [fuel] at result; cases result
  | succ k =>
    rw [fuel] at result
    change (step m (initial m word)).bind (run m k) = _ at result
    cases found : m.rules.find? (fun r =>
        r.source == 2 && r.read == (initial m word).tapes.map Tape.head) with
    | none =>
      have stuck : step m (initial m word) = none := by
        unfold step
        dsimp only
        rw [show (initial m word).state = 2 from rfl, found]
        rfl
      rw [stuck] at result
      cases result
    | some r =>
      have matchRule := List.find?_some found
      simp only [Bool.and_eq_true, beq_iff_eq] at matchRule
      refine ⟨r, List.mem_of_find?_eq_some found, matchRule.1, ?_⟩
      rw [matchRule.2]
      rfl

/-- Necessary conditions used by the native certificate filter. -/
theorem Certified.initial_rules (h : Certified m c) :
    0 < c ∧ ∀ symbol : Nat, symbol ≤ 2 →
      ∃ r ∈ m.rules, r.source = 2 ∧ r.read.head? = some symbol := by
  constructor
  · obtain ⟨_, result, _⟩ := h []
    cases c with
    | zero => cases result
    | succ k => exact Nat.succ_pos _
  · intro symbol bound
    have : symbol = 0 ∨ symbol = 1 ∨ symbol = 2 := by omega
    rcases this with rfl | rfl | rfl
    · exact first_rule h []
    · exact first_rule h [false]
    · exact first_rule h [true]

end SatSearch
