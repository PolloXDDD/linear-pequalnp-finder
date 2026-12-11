import Std

/-!
The finite phase enumerator is adapted from SOA/Solomonoff/Search/Levin.lean in
emberian/soa-lean, revision 3dd0dac5878c0277788fbfef7556a99f0b9f837a.
Apache-2.0; see third_party/soa-lean/LICENSE. Replaced mathlib's natural-number
notation, ported the membership proof to Std and added the coverage theorem.
-/
namespace Schedule

def phaseList (j : Nat) : List (Nat × Nat) :=
  (List.range ((j + 1) / 2)).flatMap fun k =>
    (List.range (2 ^ k)).map fun r => (2 ^ k - 1 + r, 2 ^ (j - (2 * k + 1)))

def gammaLen (n : Nat) := 2 * (n + 1).log2 + 1

theorem gammaLen_group {k r : Nat} (hr : r < 2 ^ k) :
    gammaLen (2 ^ k - 1 + r) = 2 * k + 1 := by
  let n := 2 ^ k - 1 + r + 1
  have hp : 0 < 2 ^ k := Nat.two_pow_pos _
  have hlo : 2 ^ k ≤ n := by dsimp [n]; omega
  have hhi : n < 2 ^ (k+1) := by rw [Nat.pow_succ]; dsimp [n]; omega
  have hn : n ≠ 0 := by omega
  have := (Nat.le_log2 hn).2 hlo
  have := (Nat.log2_lt hn).2 hhi
  change 2 * n.log2 + 1 = _
  omega

theorem mem_phaseList {j n b : Nat} :
    (n, b) ∈ phaseList j ↔ gammaLen n ≤ j ∧ b = 2 ^ (j - gammaLen n) := by
  simp only [phaseList, List.mem_flatMap, List.mem_range, List.mem_map, Prod.mk.injEq]
  constructor
  · rintro ⟨k, hk, r, hr, rfl, rfl⟩
    rw [gammaLen_group hr]
    exact ⟨by omega, rfl⟩
  · rintro ⟨hj, rfl⟩
    let k := (n+1).log2
    change 2 * k + 1 ≤ j at hj
    have hlo : 2 ^ k ≤ n+1 := Nat.log2_self_le (by omega)
    have hhi : n+1 < 2 ^ (k+1) := Nat.lt_log2_self
    rw [Nat.pow_succ] at hhi
    have hp := Nat.two_pow_pos k
    exact ⟨k, by omega, n+1-2^k, by omega, by omega, rfl⟩

/-- Every finite index gets every requested finite budget eventually. -/
theorem coverage (index budget : Nat) :
    ∃ phase fuel, (index, fuel) ∈ phaseList phase ∧ budget ≤ fuel := by
  refine ⟨gammaLen index + budget, 2^budget, mem_phaseList.mpr ⟨by omega, ?_⟩, ?_⟩
  · congr 1 <;> omega
  · exact Nat.le_of_lt Nat.lt_two_pow_self

end Schedule

def main (args : List String) : IO UInt32 := do
  let [count] := args | return 2
  let some count := count.toNat? | return 2
  for phase in [:count] do
    for (index, fuel) in Schedule.phaseList phase do
      IO.println s!"{phase} {index} {fuel}"
  return 0
