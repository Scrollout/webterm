---------------------------- MODULE Session ----------------------------
(***************************************************************************)
(* Session attach, detach, connection loss, reconnect and take-over.       *)
(*                                                                         *)
(* Design: docs/design/SESSION-LIFECYCLE.md (states, reconciliation,       *)
(*   "adoption re-attaches, it does not recreate"); gateway/app/core.py    *)
(*   `session_sources` (the one source of a session) and its guards        *)
(*   "is self" before a source clears or overwrites its entry.             *)
(* Invariants: no INV-NN states this rule directly; it underlies INV-13    *)
(*   (an idle close never touches a session in use). Safety property:      *)
(*   no session has two owners at once (research R8).                      *)
(* Bounds (MC.cfg): 2 connections - the smallest set with a take-over;     *)
(*   2 sessions - shows sessions do not interfere; the state space is      *)
(*   finite without a step bound. MC-deep.cfg: 4 connections, 3 sessions. *)
(* Simplifications: a connection is one agent link (host and backend      *)
(*   merged); each gateway step is atomic (one asyncio event loop); the    *)
(*   transcript, the hub's browsers and the `creating` state are left out. *)
(* BUG_NO_OWNER_CHECK: Attach skips the "no current owner" guard, so a    *)
(*   second connection starts streaming a session another one still owns. *)
(***************************************************************************)
EXTENDS FiniteSets, Naturals

CONSTANTS Conns, Sessions, NoConn, BUG_NO_OWNER_CHECK

VARIABLES owner,      \* session_sources: the one connection that owns each session
          streaming,  \* per connection: the sessions it forwards output for
          alive       \* the connections that are up

vars == <<owner, streaming, alive>>

TypeOK ==
    /\ owner \in [Sessions -> Conns \cup {NoConn}]
    /\ streaming \in [Conns -> SUBSET Sessions]
    /\ alive \subseteq Conns

Init ==
    /\ owner = [s \in Sessions |-> NoConn]
    /\ streaming = [c \in Conns |-> {}]
    /\ alive = Conns

\* A fresh attach (or adoption) of a session with no owner.
Attach(c, s) ==
    /\ c \in alive
    /\ s \notin streaming[c]
    /\ BUG_NO_OWNER_CHECK \/ owner[s] = NoConn
    /\ owner' = [owner EXCEPT ![s] = c]
    /\ streaming' = [streaming EXCEPT ![c] = @ \cup {s}]
    /\ UNCHANGED alive

\* A reconnect takes the session over: the old source is detached in the same step
\* (register_agent / detach_host_hubs run before the new source is used).
TakeOver(c, s) ==
    /\ c \in alive
    /\ owner[s] \notin {NoConn, c}
    /\ owner' = [owner EXCEPT ![s] = c]
    /\ streaming' = [d \in Conns |-> IF d = c THEN streaming[d] \cup {s}
                                     ELSE streaming[d] \ {s}]
    /\ UNCHANGED alive

\* A source stops streaming; it clears the owner only if it is still the owner ("is self").
Detach(c, s) ==
    /\ s \in streaming[c]
    /\ streaming' = [streaming EXCEPT ![c] = @ \ {s}]
    /\ owner' = IF owner[s] = c THEN [owner EXCEPT ![s] = NoConn] ELSE owner
    /\ UNCHANGED alive

\* The link drops: its sessions become `lost` (no owner); tmux keeps them on the host.
Lose(c) ==
    /\ c \in alive
    /\ alive' = alive \ {c}
    /\ streaming' = [streaming EXCEPT ![c] = {}]
    /\ owner' = [s \in Sessions |-> IF owner[s] = c THEN NoConn ELSE owner[s]]

Reconnect(c) ==
    /\ c \notin alive
    /\ alive' = alive \cup {c}
    /\ UNCHANGED <<owner, streaming>>

Next ==
    \/ \E c \in Conns, s \in Sessions : Attach(c, s) \/ TakeOver(c, s) \/ Detach(c, s)
    \/ \E c \in Conns : Lose(c) \/ Reconnect(c)

Spec == Init /\ [][Next]_vars

\* Safety: no session has two owners at once.
OneOwner == \A s \in Sessions : Cardinality({c \in Conns : s \in streaming[c]}) <= 1

\* A connection that streams a session is its owner of record.
StreamerIsOwner == \A c \in Conns, s \in Sessions : s \in streaming[c] => owner[s] = c
=============================================================================
