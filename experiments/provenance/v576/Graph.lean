import Closure
open Lean Monitor Reference
abbrev Node := Control × Log

-- A finite prefix is never accepted as the state space.
def explore (cfg : Config) (fuel index : Nat) (states : Array Node)
    (edges : Array (Array Nat)) : Except String Json := do
  let some s := states[index]? | do
    if states.size != edges.size then throw "truncated table"
    let rows := states.toList.zip (edges.toList.map Array.toList)
    if !Closure.check cfg rows then throw "invalid reference table"
    let some root := rows.head? | throw "empty table"
    if Closure.check cfg ((root.1,[]) :: rows.tail) then throw "accepted missing self-loop"
    if Closure.check cfg ((root.1,states.size :: root.2) :: rows.tail) then throw "accepted bad edge"
    return Json.mkObj [
      ("states",toJson states), ("edges",toJson edges),
      ("boundary",toJson (states.map (fun row => violationBit cfg row.2)))]
  match fuel with
  | 0 => throw "reference state budget exceeded"
  | n+1 =>
    let mut all := states
    let mut row := #[]
    for t in successors (semantics cfg) s do
      let target := all.idxOf t
      if target == all.size then all := all.push t
      if !row.contains target then row := row.push target
    explore cfg n (index+1) all (edges.push row)

def main : IO Unit := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let cfg : Config ← IO.ofExcept (Json.parse line >>= fromJson?)
    let g ← IO.ofExcept (explore cfg 2000 0 #[((semantics cfg).start,[])] #[])
    output.putStrLn g.compress
    output.flush
