import Std

/-! Binary CNF-SAT and deterministic, two-way infinite multitape Turing machines.
Only a transition of the table consumes one unit of machine time. -/
namespace SatSearch

abbrev NameBits := List Bool

structure Literal where
  name : NameBits
  positive : Bool
  deriving DecidableEq, Repr

abbrev Clause := List Literal
abbrev CNF := List Clause

def eval (assignment : NameBits → Bool) (f : CNF) : Bool :=
  f.all fun clause => clause.any fun lit => assignment lit.name == lit.positive

def Satisfiable (f : CNF) : Prop := ∃ assignment, eval assignment f = true

-- Each literal starts with a sign, followed by its variable's binary name.
-- Each clause starts with a clause marker. The empty word is the empty CNF.
inductive Token where
  | bit0 | bit1 | pos | neg | clause
  deriving DecidableEq, Repr

def bitToken (b : Bool) : Token := if b then .bit1 else .bit0

def literalTokens (l : Literal) : List Token :=
  (if l.positive then .pos else .neg) :: l.name.map bitToken

def clauseTokens (c : Clause) : List Token := .clause :: c.flatMap literalTokens

def tokenBits : Token → List Bool
  | .bit0   => [false, false, false]
  | .bit1   => [false, false, true]
  | .pos    => [false, true, false]
  | .neg    => [false, true, true]
  | .clause => [true, false, false]

def encode (f : CNF) : List Bool := (f.flatMap clauseTokens).flatMap tokenBits

private def unpack : List Bool → Option (List Token)
  | [] => some []
  | false :: false :: false :: rest => (unpack rest).map (Token.bit0 :: ·)
  | false :: false :: true :: rest => (unpack rest).map (Token.bit1 :: ·)
  | false :: true :: false :: rest => (unpack rest).map (Token.pos :: ·)
  | false :: true :: true :: rest => (unpack rest).map (Token.neg :: ·)
  | true :: false :: false :: rest => (unpack rest).map (Token.clause :: ·)
  | _ => none

private theorem unpack_pack (ts : List Token) :
    unpack (ts.flatMap tokenBits) = some ts := by
  induction ts with
  | nil => rfl
  | cons t ts ih => cases t <;> simp [tokenBits, unpack, ih]

private structure Parsed where
  name : NameBits
  lits : Clause
  clauses : CNF

private def collect : Token → Parsed → Parsed
  | .bit0, s => { s with name := false :: s.name }
  | .bit1, s => { s with name := true :: s.name }
  | .pos, s => ⟨[], ⟨s.name, true⟩ :: s.lits, s.clauses⟩
  | .neg, s => ⟨[], ⟨s.name, false⟩ :: s.lits, s.clauses⟩
  | .clause, s => ⟨[], [], s.lits :: s.clauses⟩

private theorem collect_name (n : NameBits) (s : Parsed) :
    (n.map bitToken).foldr collect s = { s with name := n ++ s.name } := by
  induction n with
  | nil => rfl
  | cons b n ih => cases b <;> simp [bitToken, collect, ih]

private theorem collect_literals (c d : Clause) (f : CNF) :
    (c.flatMap literalTokens).foldr collect ⟨[], d, f⟩ = ⟨[], c ++ d, f⟩ := by
  induction c with
  | nil => rfl
  | cons l c ih =>
    obtain ⟨n, b⟩ := l
    cases b <;> simp [literalTokens, List.foldr_append, ih, collect_name, collect]

private theorem collect_formula (f : CNF) :
    (f.flatMap clauseTokens).foldr collect ⟨[], [], []⟩ = ⟨[], [], f⟩ := by
  induction f with
  | nil => rfl
  | cons c f ih =>
    simp [clauseTokens, List.foldr_append, collect, ih, collect_literals]

/-- Checking the round trip also rejects stray bits, signs outside clauses,
invalid tokens, and partial final tokens. -/
def decode (word : List Bool) : Option CNF := do
  let tokens ← unpack word
  let f := (tokens.foldr collect ⟨[], [], []⟩).clauses
  if encode f = word then some f else none

@[simp] theorem decode_encode (f : CNF) : decode (encode f) = some f := by
  simp [decode, encode, unpack_pack, collect_formula]

theorem encode_injective {f g : CNF} (h : encode f = encode g) : f = g := by
  have e := congrArg decode h
  simpa using e

/-- SAT as a language of binary words, including rejection of malformed words. -/
def SatWord (word : List Bool) : Prop := ∃ f, decode word = some f ∧ Satisfiable f

@[simp] theorem satWord_encode (f : CNF) : SatWord (encode f) ↔ Satisfiable f := by
  simp [SatWord]

inductive Move where
  | left | stay | right
  deriving DecidableEq, Repr

structure Rule where
  source : Nat
  read : List Nat
  next : Nat
  write : List Nat
  move : List Move
  deriving DecidableEq, Repr

structure Machine where
  extraTapes : Nat
  rules : List Rule
  deriving DecidableEq, Repr

-- A finite table mentions finitely many states and tape symbols, even though
-- their identifiers and the number of work tapes have no global upper bound.
structure Tape where
  left : List Nat
  head : Nat
  right : List Nat
  deriving DecidableEq, Repr

def blank : Tape := ⟨[], 0, []⟩

def onTape (word : List Bool) : Tape :=
  let cells := word.map fun b => if b then 2 else 1
  ⟨[], cells.headD 0, cells.tail⟩

def writeMove (t : Tape) (symbol : Nat) : Move → Tape
  | .left => ⟨t.left.tail, t.left.headD 0, symbol :: t.right⟩
  | .stay => { t with head := symbol }
  | .right => ⟨symbol :: t.left, t.right.headD 0, t.right.tail⟩

structure Config where
  state : Nat
  tapes : List Tape
  deriving DecidableEq, Repr

def initial (m : Machine) (word : List Bool) : Config :=
  ⟨2, onTape word :: List.replicate m.extraTapes blank⟩

/-- The first matching rule is used. Missing and malformed transitions get
stuck and cannot certify an answer. Reads precede all writes and head moves. -/
def step (m : Machine) (cfg : Config) : Option Config := do
  let heads := cfg.tapes.map Tape.head
  let r ← m.rules.find? fun r => r.source == cfg.state && r.read == heads
  if r.write.length != heads.length || r.move.length != heads.length then none
  else
    let tapes := cfg.tapes.zipWith (fun t sm => writeMove t sm.1 sm.2) (r.write.zip r.move)
    some ⟨r.next, tapes⟩

/-- State 0 rejects, state 1 accepts, state 2 starts. A halt exactly at the
fuel limit counts. A timeout or a stuck machine has no Boolean result. -/
def run (m : Machine) (fuel : Nat) (cfg : Config) : Option Bool :=
  match cfg.state with
  | 0 => some false
  | 1 => some true
  | _ + 2 =>
    match fuel with
    | 0 => none
    | k + 1 => (step m cfg).bind (run m k)

/-- The cost is in transitions as a function of binary input length. Both
answers, including rejection of malformed input, are covered. -/
def Certified (m : Machine) (constant : Nat) : Prop :=
  ∀ word : List Bool, ∃ answer : Bool,
    run m (constant * (word.length + 1)) (initial m word) = some answer ∧
    (answer = true ↔ SatWord word)

theorem Certified.solves (h : Certified m c) (f : CNF) :
    ∃ answer : Bool,
      run m (c * ((encode f).length + 1)) (initial m (encode f)) = some answer ∧
      (answer = true ↔ Satisfiable f) := by
  simpa using h (encode f)

theorem Certified.rejects_malformed (h : Certified m c) {word : List Bool}
    (bad : decode word = none) :
    run m (c * (word.length + 1)) (initial m word) = some false := by
  obtain ⟨answer, result, spec⟩ := h word
  cases answer with
  | false => exact result
  | true =>
    obtain ⟨_, parsed, _⟩ := spec.mp rfl
    simp [bad] at parsed

structure Certificate where
  machine : Machine
  constant : Nat
  correct : Certified machine constant

-- Boundary checks for the language and the transition model.
example : Satisfiable [] := ⟨fun _ => false, rfl⟩

example : ¬ Satisfiable [[⟨[], true⟩], [⟨[], false⟩]] := by
  rintro ⟨a, h⟩
  cases b : a [] <;> simp [eval, b] at h

example : ¬ SatWord [true] := by
  rintro ⟨f, h, _⟩
  cases h

private def copyAndCheck : Machine := ⟨1, [
  ⟨2, [2, 0], 3, [2, 2], [.right, .right]⟩,
  ⟨3, [0, 0], 4, [0, 0], [.left, .left]⟩,
  ⟨4, [2, 2], 1, [2, 2], [.stay, .stay]⟩]⟩

example : run copyAndCheck 2 (initial copyAndCheck [true]) = none := by decide
example : run copyAndCheck 3 (initial copyAndCheck [true]) = some true := by decide

end SatSearch
