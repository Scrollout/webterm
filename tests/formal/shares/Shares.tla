---------------------------- MODULE Shares ----------------------------
(***************************************************************************)
(* Share create, use and revoke, racing with streams that use the share.   *)
(*                                                                         *)
(* Design: docs/design/INVARIANTS.md INV-05; gateway/app/shares.py;        *)
(*   gateway/app/txstore.py revocation counters and fences (12.11.2):     *)
(*   `revoking()` bumps the epoch and sets a fence BEFORE the access-      *)
(*   reducing commit, bumps again and clears the fence after it; streams   *)
(*   re-check before every chunk (Revoked on an epoch change, NeedsReauth  *)
(*   while a fence is pending); tests/share_scope_test.py.                 *)
(* Invariants: INV-05 - shared access never outlives the person who        *)
(*   shared. Safety property: no access after revocation is committed      *)
(*   (research R8).                                                        *)
(* Bounds (MC.cfg): 1 share, 2 streams - one stream authorized before    *)
(*   and one during the revocation; a revoked share stays revoked, so the  *)
(*   epoch reaches 2 (MaxEpoch 4 only bounds the type). MC-deep.cfg:       *)
(*   4 streams.                                                            *)
(* Simplifications: one sid (per-sid and global epochs behave alike);     *)
(*   authorization is one read of `revoked`; a share, once revoked, stays  *)
(*   revoked (a new share is a new sid); caches are folded into the epoch. *)
(* BUG_STALE_GRANT: a stream sends a chunk on its cached authorization,   *)
(*   without re-checking the epoch.                                        *)
(***************************************************************************)
EXTENDS Naturals

CONSTANTS Streams, MaxEpoch, BUG_STALE_GRANT

VARIABLES revoked,    \* the revocation is committed in the database
          phase,      \* revocation: "idle" | "fenced" (bumped, before commit) | "committed"
          epoch,      \* sid_epoch
          st,         \* [stream]: "off" | "authorized" | "open" | "aborted"
          snap,       \* [stream]: epoch read when authorized
          leaked      \* ghost: a chunk was sent after the revocation committed

vars == <<revoked, phase, epoch, st, snap, leaked>>

Init ==
    /\ revoked = FALSE /\ phase = "idle" /\ epoch = 0
    /\ st = [s \in Streams |-> "off"] /\ snap = [s \in Streams |-> 0]
    /\ leaked = FALSE

Bump == epoch' = IF epoch < MaxEpoch THEN epoch + 1 ELSE epoch

\* revoking(): bump and fence before the commit.
BeginRevoke ==
    /\ phase = "idle" /\ ~revoked
    /\ phase' = "fenced" /\ Bump
    /\ UNCHANGED <<revoked, st, snap, leaked>>

Commit ==
    /\ phase = "fenced"
    /\ revoked' = TRUE /\ phase' = "committed"
    /\ UNCHANGED <<epoch, st, snap, leaked>>

\* After the commit: bump again and clear the fence.
EndRevoke ==
    /\ phase = "committed"
    /\ phase' = "idle" /\ Bump
    /\ UNCHANGED <<revoked, st, snap, leaked>>

\* Authorization: read the share's state and the epoch; refused while revoked or fenced.
Authorize(s) ==
    /\ st[s] = "off"
    /\ ~revoked /\ phase = "idle"
    /\ st' = [st EXCEPT ![s] = "authorized"] /\ snap' = [snap EXCEPT ![s] = epoch]
    /\ UNCHANGED <<revoked, phase, epoch, leaked>>

Open(s) ==
    /\ st[s] = "authorized"
    /\ st' = [st EXCEPT ![s] = "open"]
    /\ UNCHANGED <<revoked, phase, epoch, snap, leaked>>

\* Before every chunk: an epoch change aborts the stream (Revoked); a pending fence
\* makes it wait (NeedsReauth). With the bug, the cached authorization is trusted.
Chunk(s) ==
    /\ st[s] = "open"
    /\ IF BUG_STALE_GRANT \/ (epoch = snap[s] /\ phase = "idle")
         THEN /\ leaked' = (leaked \/ revoked)
              /\ UNCHANGED st
         ELSE /\ epoch # snap[s]
              /\ st' = [st EXCEPT ![s] = "aborted"]
              /\ UNCHANGED leaked
    /\ UNCHANGED <<revoked, phase, epoch, snap>>

Next ==
    \/ BeginRevoke \/ Commit \/ EndRevoke
    \/ \E s \in Streams : Authorize(s) \/ Open(s) \/ Chunk(s)

Spec == Init /\ [][Next]_vars

\* Safety: no access after revocation is committed.
NoAccessAfterRevoke == ~leaked
=============================================================================
