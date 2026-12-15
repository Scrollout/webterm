---------------------------- MODULE Fencing ----------------------------
(***************************************************************************)
(* Gateways racing for one data volume.                                    *)
(*                                                                         *)
(* Design: constitution Factor 6 (single-writer store: exactly one gateway *)
(*   instance serves a data volume); gateway/app/keys.py `acquire_lock`:   *)
(*   an exclusive, non-blocking flock on DATA_DIR/.lock, held for the      *)
(*   process's whole life, after `_trusted_owner_mode` refuses a DATA_DIR  *)
(*   or .lock that others can write ("otherwise a third party can replace  *)
(*   the .lock name and flock excludes nothing"). The agent-side instance  *)
(*   fence (tests/instance_fence_test.py) applies the same rule to a host  *)
(*   token; this model covers the volume.                                  *)
(* Invariants: Factor 6; INV-14 relies on it (a protected volume is opened *)
(*   by one process). Safety property: at most one gateway serves the      *)
(*   volume (research R8).                                                 *)
(* Bounds (MC.cfg): 3 gateways - two racers plus one restart; 3 lock-file *)
(*   inodes - the original plus two replacements; both directory modes.   *)
(*   MC-deep.cfg: 5 gateways, 5 inodes.                                    *)
(* Simplifications: flock is modelled per inode and released only by      *)
(*   process exit (as in the kernel); open, check and lock are one step    *)
(*   (the check reads the opened fd, so the name cannot move in between);  *)
(*   the maintenance lock (.maint.lock) is left out.                       *)
(* Design finding (Finding.cfg, deferred-targets.json "fencing: lock name *)
(*   trusted after boot"): the owner and mode check runs only at boot. If  *)
(*   DATA_DIR becomes writable while a gateway runs, a third party replaces *)
(*   .lock, and the mode is fixed again, a second gateway boots on the new *)
(*   file: two servers. MC.cfg sets RuntimeModeChanges = FALSE; the gap is *)
(*   recorded, not fixed here (FR-031).                                    *)
(* BUG_NO_FENCE_TOKEN: boot skips the trusted owner and mode check, so a   *)
(*   replaced .lock is a different flock and no longer fences anyone.      *)
(***************************************************************************)
EXTENDS FiniteSets, Naturals

CONSTANTS Gateways, Inodes, DirWritableByOthers, RuntimeModeChanges, BUG_NO_FENCE_TOKEN

VARIABLES name,      \* the inode the name DATA_DIR/.lock points to
          holder,    \* [inode]: the gateway holding its flock, or "none"
          serving,   \* the gateways serving the volume
          used,      \* inodes that ever existed (a replacement needs a fresh one)
          writable   \* DATA_DIR or .lock writable by others (misconfiguration)

vars == <<name, holder, serving, used, writable>>

Init ==
    /\ name \in Inodes
    /\ used = {name}
    /\ holder = [i \in Inodes |-> "none"]
    /\ serving = {}
    /\ writable \in IF DirWritableByOthers THEN {TRUE, FALSE} ELSE {FALSE}

\* Boot: open the current name, check owner and mode, then flock it (exclusive, non-blocking).
Boot(g) ==
    /\ g \notin serving
    /\ BUG_NO_FENCE_TOKEN \/ ~writable                  \* _trusted_owner_mode
    /\ holder[name] = "none"                             \* LOCK_EX | LOCK_NB
    /\ holder' = [holder EXCEPT ![name] = g]
    /\ serving' = serving \cup {g}
    /\ UNCHANGED <<name, used, writable>>

\* The process exits (crash, stop, restart): the kernel drops its flocks.
Exit(g) ==
    /\ g \in serving
    /\ serving' = serving \ {g}
    /\ holder' = [i \in Inodes |-> IF holder[i] = g THEN "none" ELSE holder[i]]
    /\ UNCHANGED <<name, used, writable>>

\* A third party replaces the .lock name with a new file; possible only when others can write.
Replace ==
    /\ writable
    /\ \E i \in Inodes \ used :
        /\ name' = i
        /\ used' = used \cup {i}
    /\ UNCHANGED <<holder, serving, writable>>

\* An administrator changes the mode of DATA_DIR or .lock while a gateway runs.
\* The owner and mode check runs only at boot, so a running gateway does not see it.
ChangeMode ==
    /\ RuntimeModeChanges
    /\ writable' = ~writable
    /\ UNCHANGED <<name, holder, serving, used>>

Next == Replace \/ ChangeMode \/ \E g \in Gateways : Boot(g) \/ Exit(g)

Spec == Init /\ [][Next]_vars

\* Safety: at most one gateway serves the volume.
OneServer == Cardinality(serving) <= 1

\* A serving gateway holds a flock.
ServerHoldsLock == \A g \in serving : \E i \in Inodes : holder[i] = g
=============================================================================
