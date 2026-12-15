--------------------------- MODULE Supersede ---------------------------
(***************************************************************************)
(* Agent connect, reconnect and supersede.                                 *)
(*                                                                         *)
(* Design: docs/design/AGENT-63.md; gateway/app/core.py `register_agent`: *)
(*   a new connection for a host replaces `sources[host]`, the old one is *)
(*   told to disconnect, and the host's hubs are detached at once          *)
(*   (`detach_host_hubs`) because the old connection's `_shutdown` runs on *)
(*   a later tick; tests/agent_supersede_test.py (dual-WAN reconnect).     *)
(* Invariants: no INV-NN states this rule; INV-12 (an mTLS host never goes *)
(*   back to the token) and the instance fence decide who may connect.     *)
(*   Safety property: a superseded connection never receives input         *)
(*   (research R8).                                                        *)
(* Bounds (MC.cfg): 1 host, 3 connections - one supersede and one more     *)
(*   reconnect; 1 session hub - input goes through the hub; finite with no *)
(*   step bound. MC-deep.cfg: 5 connections, 3 hubs.                       *)
(* Simplifications: each gateway step is atomic (one asyncio loop); a     *)
(*   connection id is never reused; the agent's own reconciliation is one  *)
(*   step (re-attach a detached hub to the current source).                *)
(* BUG_LATE_SUPERSEDE: hubs are not detached at supersede (the agent 63   *)
(*   bug): they keep pointing at the old connection until its delayed      *)
(*   shutdown, and input typed meanwhile goes to it.                       *)
(***************************************************************************)
EXTENDS FiniteSets, Naturals

CONSTANTS Conns, Hubs, NoConn, BUG_LATE_SUPERSEDE

VARIABLES current,     \* sources[host]: the connection the gateway uses, or NoConn
          superseded,  \* connections replaced by a newer one, not yet shut down
          closed,      \* connections whose shutdown has run
          started,     \* connections that have connected at least once
          attached,    \* [hub]: the connection the hub sends input to, or NoConn
          badInput     \* ghost: input was sent to a superseded or closed connection

vars == <<current, superseded, closed, started, attached, badInput>>

Init ==
    /\ current = NoConn
    /\ superseded = {} /\ closed = {} /\ started = {}
    /\ attached = [h \in Hubs |-> NoConn]
    /\ badInput = FALSE

\* register_agent: a new connection; an existing one is superseded in the same step.
Connect(c) ==
    /\ c \notin started
    /\ started' = started \cup {c}
    /\ current' = c
    /\ superseded' = IF current = NoConn THEN superseded ELSE superseded \cup {current}
    /\ attached' = IF current # NoConn /\ ~BUG_LATE_SUPERSEDE
                     THEN [h \in Hubs |-> IF attached[h] = current THEN NoConn ELSE attached[h]]
                     ELSE attached
    /\ UNCHANGED <<closed, badInput>>

\* The old connection's _shutdown runs on a later tick. It detaches hubs only if it is
\* still current (`was_current`), which a superseded connection never is.
Shutdown(c) ==
    /\ c \in superseded
    /\ superseded' = superseded \ {c}
    /\ closed' = closed \cup {c}
    /\ attached' = IF current = c
                     THEN [h \in Hubs |-> IF attached[h] = c THEN NoConn ELSE attached[h]]
                     ELSE attached
    /\ UNCHANGED <<current, started, badInput>>

\* The current connection drops (network gone): it shuts down while still current.
Drop ==
    /\ current # NoConn
    /\ closed' = closed \cup {current}
    /\ attached' = [h \in Hubs |-> IF attached[h] = current THEN NoConn ELSE attached[h]]
    /\ current' = NoConn
    /\ UNCHANGED <<superseded, started, badInput>>

\* Reconciliation on the current connection re-attaches a detached hub
\* (ensure_attached is a no-op for a hub that still looks attached).
Reattach(h) ==
    /\ current # NoConn
    /\ attached[h] = NoConn
    /\ attached' = [attached EXCEPT ![h] = current]
    /\ UNCHANGED <<current, superseded, closed, started, badInput>>

\* A browser types into hub h: the bytes go to the hub's attached connection.
Input(h) ==
    /\ attached[h] # NoConn
    /\ badInput' = (badInput \/ attached[h] \in superseded \/ attached[h] \in closed)
    /\ UNCHANGED <<current, superseded, closed, started, attached>>

Next ==
    \/ Drop
    \/ \E c \in Conns : Connect(c) \/ Shutdown(c)
    \/ \E h \in Hubs : Reattach(h) \/ Input(h)

Spec == Init /\ [][Next]_vars

\* Safety: a superseded connection never receives input.
NoInputToSuperseded == ~badInput

\* A hub is attached only to the current connection.
HubOnCurrent == \A h \in Hubs : attached[h] \in {NoConn, current}
=============================================================================
