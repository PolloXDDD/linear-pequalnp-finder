import Model
import Lean.Data.Json

/-! Each ordinal describes one finite experiment. Prefix codes with leftover bits are
skipped. The round-trip theorem below ensures that every machine, binary input and
finite time horizon occurs. This traversal is independent of the proof search. -/
namespace SatSearch.Explorer

/-- The decoder has structural fuel for nested lists. This is bounded by the
length of the supplied code, independently of the simulated machine time. -/
structure Codec (α : Type) where
  put : α → List Bool
  get : Nat → List Bool → Option (α × List Bool)
  roundtrip : ∀ a tail n, (put a).length ≤ n → get n (put a ++ tail) = some (a, tail)

private def boolC : Codec Bool where
  put a := [a]
  get _ bs := match bs with
    | b :: rest => some (b, rest)
    | [] => none
  roundtrip _ _ _ _ := rfl

private def unitC : Codec Unit where
  put _ := []
  get _ bs := some ((), bs)
  roundtrip _ _ _ _ := rfl

private def productC (a : Codec α) (b : Codec β) : Codec (α × β) where
  put p := a.put p.1 ++ b.put p.2
  get n bs := do
    let (x, bs) ← a.get n bs
    let (y, bs) ← b.get n bs
    return ((x, y), bs)
  roundtrip := by
    rintro ⟨x, y⟩ tail n h
    simp only [List.length_append] at h
    simp [List.append_assoc, a.roundtrip x _ n (by omega),
      b.roundtrip y _ n (by omega)]

private def mapC (c : Codec α) (to : α → β) (fromB : β → α)
    (inv : ∀ b, to (fromB b) = b) : Codec β where
  put b := c.put (fromB b)
  get n bs := (c.get n bs).map fun (a, rest) => (to a, rest)
  roundtrip := by
    intro b tail n h
    simp [c.roundtrip _ _ _ h, inv]

private def listPut (c : Codec α) : List α → List Bool
  | [] => [false]
  | x :: xs => true :: (c.put x ++ listPut c xs)

private def listGet (c : Codec α) : Nat → List Bool → Option (List α × List Bool)
  | 0, _ => none
  | _ + 1, false :: rest => some ([], rest)
  | n + 1, true :: rest => do
    let (x, rest) ← c.get n rest
    let (xs, rest) ← listGet c n rest
    return (x :: xs, rest)
  | _ + 1, [] => none

private def listC (c : Codec α) : Codec (List α) where
  put := listPut c
  get := listGet c
  roundtrip := by
    intro xs
    induction xs with
    | nil =>
      intro tail n h
      cases n <;> simp_all [listPut, listGet]
    | cons x xs ih =>
      intro tail n h
      simp only [listPut, List.length_cons, List.length_append] at h
      cases n with
      | zero => omega
      | succ n =>
        simp [listPut, listGet, List.append_assoc, c.roundtrip x _ n (by omega),
          ih _ n (by omega)]

private def natC := mapC (listC unitC) List.length (fun n => List.replicate n ())
    (by simp)

-- Bias source state zero in the code towards the distinguished initial state.
private def swapStart : Nat → Nat
  | 0 => 2
  | 1 => 1
  | 2 => 0
  | n + 3 => n + 3

private def sourceC := mapC natC swapStart swapStart (by
  intro n; cases n with
  | zero => rfl
  | succ n => cases n with
    | zero => rfl
    | succ n => cases n <;> rfl)

private def moveC := mapC natC
    (fun | 0 => Move.stay | 1 => .left | _ + 2 => .right)
    (fun | .stay => 0 | .left => 1 | .right => 2) (by intro m; cases m <;> rfl)

private def ruleC : Codec Rule := mapC
    (productC sourceC (productC natC
      (productC (listC natC) (productC (listC natC) (listC moveC)))))
    (fun (s, t, r, w, d) => ⟨s, r, t, w, d⟩)
    (fun r => (r.source, r.next, r.read, r.write, r.move)) (by intro r; rfl)

private def machineC : Codec Machine := mapC (productC natC (listC ruleC))
    (fun (n, rs) => ⟨n, rs⟩) (fun m => (m.extraTapes, m.rules)) (by intro m; rfl)

abbrev Experiment := Nat × List Bool × Machine

private def experimentC := productC natC (productC (listC boolC) machineC)

/-- Shortlex ranking with the first bit least significant within each length. -/
private def bits : Nat → List Bool
  | 0 => []
  | n + 1 => (n % 2 == 1) :: bits (n / 2)
termination_by n => n
decreasing_by omega

private def ordinal : List Bool → Nat
  | [] => 0
  | false :: bs => 2 * ordinal bs + 1
  | true :: bs => 2 * ordinal bs + 2

private theorem bits_ordinal (bs : List Bool) : bits (ordinal bs) = bs := by
  induction bs with
  | nil => simp [ordinal, bits]
  | cons b bs ih =>
    have h : (2 * ordinal bs + 1) / 2 = ordinal bs := by omega
    cases b <;> simp [ordinal, bits, Nat.add_assoc, ih, Nat.mul_comm, h]

def experimentAt (i : Nat) : Option Experiment :=
  let bs := bits i
  match experimentC.get bs.length bs with
  | some (x, []) => some x
  | _ => none

theorem covers (x : Experiment) : ∃ i, experimentAt i = some x := by
  refine ⟨ordinal (experimentC.put x), ?_⟩
  have h := experimentC.roundtrip x [] (experimentC.put x).length (Nat.le_refl _)
  simp only [List.append_nil] at h
  simp [experimentAt, bits_ordinal, h]

private inductive Status where
  | accepted | rejected | stuck | running
  deriving Repr

private def trace (m : Machine) (n : Nat) (cfg : Config) : Nat × Nat × Status :=
  match cfg.state with
  | 0 => (0, 0, .rejected)
  | 1 => (0, 1, .accepted)
  | s + 2 =>
    match n with
    | 0 => (0, s + 2, .running)
    | k + 1 =>
      match step m cfg with
      | none => (0, s + 2, .stuck)
      | some cfg' =>
        let (steps, state, status) := trace m k cfg'
        (steps + 1, state, status)

private def Status.result : Status → Option Bool
  | .accepted => some true
  | .rejected => some false
  | .stuck | .running => none

private theorem trace_agrees (m : Machine) (n : Nat) (cfg : Config) :
    (trace m n cfg).2.2.result = run m n cfg := by
  induction n generalizing cfg with
  | zero =>
    match h : cfg.state with
    | 0 | 1 | _ + 2 => simp [trace, run, h, Status.result]
  | succ n ih =>
    match h : cfg.state with
    | 0 | 1 => simp [trace, run, h, Status.result]
    | _ + 2 =>
      cases e : step m cfg with
      | none => simp [trace, run, h, e, Status.result]
      | some cfg' =>
        conv => lhs; rw [trace]
        conv => rhs; rw [run]
        simp only [h, e, Option.bind_some]
        exact ih cfg'

-- Start on two blank tapes, write 7 on the work tape, read it one
-- transition later, then accept. Horizon one is observed before the halt.
private def sample : Machine := ⟨1, [
  ⟨2, [0, 0], 3, [0, 7], [.left, .stay]⟩,
  ⟨3, [0, 7], 1, [0, 0], [.right, .right]⟩]⟩

example : (trace sample 1 (initial sample [])).1 = 1 ∧
    (trace sample 1 (initial sample [])).2.1 = 3 := by decide

example : (trace sample 2 (initial sample [])).1 = 2 ∧
    (trace sample 2 (initial sample [])).2.2.result = some true := by decide

private structure Totals where
  experiments : Nat := 0
  transitions : Nat := 0
  accepted : Nat := 0
  rejected : Nat := 0
  stuck : Nat := 0
  running : Nat := 0
  lastState : Option Nat := none
  deriving Lean.ToJson

private def visit (i : Nat) (stats : Totals) : Totals := Id.run do
  let some (horizon, word, machine) := experimentAt i | return stats
  let (steps, state, status) := trace machine horizon (initial machine word)
  let s := { stats with transitions := stats.transitions + steps,
                        experiments := stats.experiments + 1, lastState := some state }
  return match status with
  | .accepted => { s with accepted := s.accepted + 1 }
  | .rejected => { s with rejected := s.rejected + 1 }
  | .stuck => { s with stuck := s.stuck + 1 }
  | .running => { s with running := s.running + 1 }

def batch (start count : Nat) : Lean.Json := Id.run do
  let mut s : Totals := {}
  for i in [start:start+count] do
    s := visit i s
  return Lean.Json.mkObj [("start", toString start), ("next", toString (start+count)),
                          ("batch", Lean.toJson s)]

end SatSearch.Explorer

def main (args : List String) : IO UInt32 := do
  if let [s, n] := args then
    if let some start := s.toNat? then
      if let some count := n.toNat? then
        IO.println (SatSearch.Explorer.batch start count).compress
        return 0
  IO.eprintln "Usage: explore START COUNT"
  return 2
