import Lean
import Model

/-! Checker for data-only descriptions. See CERTIFICATES.md for the binary grammar. -/
open Lean

namespace CheckCert

abbrev Bits := List Bool
abbrev Parser := StateT Bits Option

def bit : Parser Bool
  | b :: bs => some (b, bs)
  | [] => none

def unary : Parser Nat := fun bits =>
  let ones := bits.takeWhile id
  match bits.drop ones.length with
  | false :: rest => some (ones.length, rest)
  | _ => none

/-- Elias gamma of n+1, using ones followed by a zero for the length prefix. -/
def number : Parser Nat := do
  let width ← unary
  let mut n := 1
  for _ in [:width] do n := 2 * n + (if ← bit then 1 else 0)
  return n - 1

partial def sequenceOf {α : Type} (elem : Parser α) : Parser (List α) := do
  if ← bit then return (← elem) :: (← sequenceOf elem)
  else return []

def listExpr (ty : Name) (xs : List Expr) : Expr :=
  let t := mkConst ty
  xs.foldr (fun h tail => mkApp3 (mkConst `List.cons [.zero]) t h tail)
    (mkApp (mkConst `List.nil [.zero]) t)

def numbers : Parser Expr := do
  return listExpr `Nat ((← sequenceOf number).map mkNatLit)

def move : Parser Expr := do
  if !(← bit) then return mkConst `SatSearch.Move.left
  if ← bit then return mkConst `SatSearch.Move.right
  return mkConst `SatSearch.Move.stay

def rule : Parser Expr := do
  let src ← number
  let reads ← numbers
  let dest ← number
  let writes ← numbers
  let moves ← sequenceOf move
  return mkApp5 (mkConst `SatSearch.Rule.mk) (mkNatLit src) reads
    (mkNatLit dest) writes (listExpr `SatSearch.Move moves)

def nameAt (names : Array Name) : Parser Name := do
  let i ← number
  match names[i]? with
  | some n => return n
  | none => failure

/-- Closed universe levels reduce to natural heights; each successor costs a bit. -/
def level : Parser Level := do
  return (← unary).repeat Level.succ Level.zero

partial def term (names : Array Name) : Parser Expr := do
  match ← unary with
  | 0 => return .bvar (← number)
  | 1 => return .const (← nameAt names) (← sequenceOf level)
  | 2 => return .app (← term names) (← term names)
  | 3 => return .lam .anonymous (← term names) (← term names) .default
  | 4 => return .forallE .anonymous (← term names) (← term names) .default
  | 5 => return .letE .anonymous (← term names) (← term names) (← term names) false
  | 6 => return mkNatLit (← number)
  | 7 => return .sort (← level)
  | 8 => return .proj (← nameAt names) (← number) (← term names)
  | _ => failure

def certificate (names : Array Name) : Parser Expr := do
  let k ← number
  let rules ← sequenceOf rule
  let c ← number
  let machine := mkApp2 (mkConst `SatSearch.Machine.mk) (mkNatLit k)
    (listExpr `SatSearch.Rule rules)
  return mkApp3 (mkConst `SatSearch.Certificate.mk) machine (mkNatLit c) (← term names)

def decode (names : Array Name) (input : String) : Option Expr := do
  let bits ← input.toList.mapM fun ch =>
    if ch == '1' then some true else if ch == '0' then some false else none
  let (cert, []) ← (certificate names).run bits | none
  return cert

def allowedAxioms (env : Environment) (decl : Name) : Bool :=
  let (_, used) := ((CollectAxioms.collect decl).run env).run {}
  used.axioms.all fun n => n == `propext || n == `Classical.choice || n == `Quot.sound

/-- A positive budget is in kernel heartbeats. Zero in the native kernel API means unlimited. -/
def verify (env : Environment) (fuel : Nat) (type value : Expr) : UInt32 := Id.run do
  let name := `SatSearchCandidate
  let declaration := Declaration.defnDecl {
    name, levelParams := [], type, value, hints := .opaque, safety := .safe }
  let limit := if fuel < USize.size then fuel.toUSize else 0
  match env.addDeclCore limit declaration none (doCheck := true) with
  | .ok checked => return if allowedAxioms checked name then 0 else 1
  | .error .deterministicTimeout | .error .deepRecursion | .error .excessiveMemory
  | .error .interrupted => return 2
  | .error _ => return 1

def sortedNames (env : Environment) : Array Name :=
  (env.constants.toList.map Prod.fst).toArray.qsort Name.lt

private def natCode (n : Nat) : Bits := Id.run do
  let k := (n+1).log2
  let suffix := (List.range k).reverse.map fun i => (n+1).testBit i
  return List.replicate k true ++ [false] ++ suffix

/-- Tests both paths of the kernel boundary and decodes a deliberately ill-typed SAT certificate. -/
def selfTest (env : Environment) (names : Array Name) : Bool := Id.run do
  let some i := names.idxOf? `True.intro | return false
  let data := [false, false, false] ++ [true, false] ++ natCode i ++ [false]
  let code := String.mk (data.map fun b => if b then '1' else '0')
  let some candidate := decode names code | return false
  let some (witness, []) := (term names).run (data.drop 3) | return false
  let forged := mkApp2 (mkConst `sorryAx [.zero]) (mkConst `True) (mkConst `Bool.false)
  let fuel := 10000000
  return verify env fuel (mkConst `True) witness == 0 &&
    verify env fuel (mkConst `SatSearch.Certificate) candidate == 1 &&
    verify env fuel (mkConst `True) forged == 1 &&
    (decode names (code ++ "0")).isNone

end CheckCert

def main (args : List String) : IO UInt32 := do
  let selfTest := args == ["--self-test"]
  let fuel := (args.head?.bind String.toNat?).getD 0
  unless selfTest || (args.length == 1 && fuel > 0) do
    IO.eprintln "usage: checkcert POSITIVE_KERNEL_HEARTBEATS < candidate.bits"
    return 3
  initSearchPath (← findSysroot)
  let env ← importModules #[{module := `Model}] {} (trustLevel := 0)
  let names := CheckCert.sortedNames env
  if selfTest then
    if CheckCert.selfTest env names then return 0
    IO.eprintln "checker self-test failed"
    return 3
  let stdin ← IO.getStdin
  let line ← stdin.getLine
  unless (← stdin.getLine).isEmpty do return 1
  let input := line.dropRight (if line.endsWith "\n" then 1 else 0)
  let some value := CheckCert.decode names input | return 1
  let result := CheckCert.verify env fuel (mkConst `SatSearch.Certificate) value
  if result == 0 then
    let .app (.app (.app _ machine) constant) _ := value
      | throw (IO.userError "internal certificate layout mismatch")
    IO.println s!"machine = {machine}"
    IO.println s!"constant = {constant}"
  return result
