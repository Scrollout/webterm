---------------------------- MODULE StepUp ----------------------------
(***************************************************************************)
(* Step-up grant, use, expiry, and a foreign grant.                        *)
(*                                                                         *)
(* Design: docs/design/INVARIANTS.md INV-04; gateway/app/stepup.py         *)
(*   (`consume_factor`, `require_host_stepup`) and security.py (grant and  *)
(*   window mechanics).                                                    *)
(* Invariants: INV-04 - step-up is per user and host, short, and capped:   *)
(*   a grant is single-use and short (STEPUP_TTL), the window closes after *)
(*   IDLE of inactivity and never lasts more than MAX (STEPUP_WINDOW_MAX). *)
(* Safety property: no privileged action under an expired or foreign      *)
(*   grant (research R8).                                                  *)
(* Bounds (MC.cfg): 2 users x 1 host - a foreign grant needs a second    *)
(*   user; hosts are symmetric to users here (grants are keyed by both).   *)
(*   Abstract ticks TTL 1, IDLE 1, MAX 3 keep the real order              *)
(*   (120 s <= 5 min < 60 min). Ages stop at limit + 1, so the state space *)
(*   is finite with no time horizon. MC-deep.cfg: 3 users, IDLE 2, MAX 4.  *)
(* Simplifications: one grant per user and host; a factor is always real  *)
(*   (the password-only and SSO auth_time paths are left out); terminals   *)
(*   opened in the window and background copies are not modelled.         *)
(* BUG_SKIP_EXPIRY: a privileged action checks only that a window was     *)
(*   opened, not that it is still inside its idle and maximum limits.      *)
(***************************************************************************)
EXTENDS Integers

CONSTANTS Users, Hosts, TTL, IDLE, MAX, BUG_SKIP_EXPIRY

None == -1
Up(a, cap) == IF a = None THEN None ELSE IF a >= cap THEN cap ELSE a + 1

VARIABLES grantAge,   \* [u][h]: age of the unused grant, or None
          openAge,    \* [u][h]: age of the window, or None (no window)
          idleAge,    \* [u][h]: time since the window was last used
          factorAge,  \* ghost [u][h]: time since user u last gave a real factor for host h
          bad         \* ghost: a privileged action ran without a valid window of its own

vars == <<grantAge, openAge, idleAge, factorAge, bad>>

UH(v) == [u \in Users |-> [h \in Hosts |-> v]]

Init ==
    /\ grantAge = UH(None) /\ openAge = UH(None) /\ idleAge = UH(None)
    /\ factorAge = UH(None)
    /\ bad = FALSE

\* Time passes for every grant and window at once (one global clock).
Tick ==
    /\ grantAge' = [u \in Users |-> [h \in Hosts |-> Up(grantAge[u][h], TTL + 1)]]
    /\ openAge' = [u \in Users |-> [h \in Hosts |-> Up(openAge[u][h], MAX + 1)]]
    /\ idleAge' = [u \in Users |-> [h \in Hosts |-> Up(idleAge[u][h], IDLE + 1)]]
    /\ factorAge' = [u \in Users |-> [h \in Hosts |-> Up(factorAge[u][h], MAX + TTL + 1)]]
    /\ UNCHANGED bad

\* User u gives a second factor for host h: a single-use grant for (u, h) only.
Factor(u, h) ==
    /\ grantAge' = [grantAge EXCEPT ![u][h] = 0]
    /\ factorAge' = [factorAge EXCEPT ![u][h] = 0]
    /\ UNCHANGED <<openAge, idleAge, bad>>

\* consume_factor: the grant must belong to (u, h) and be fresh; it is used up.
Consume(u, h) ==
    /\ grantAge[u][h] # None
    /\ grantAge[u][h] <= TTL
    /\ grantAge' = [grantAge EXCEPT ![u][h] = None]
    /\ openAge' = [openAge EXCEPT ![u][h] = 0]
    /\ idleAge' = [idleAge EXCEPT ![u][h] = 0]
    /\ UNCHANGED <<factorAge, bad>>

WindowOpen(u, h) ==
    /\ openAge[u][h] # None
    /\ BUG_SKIP_EXPIRY \/ (idleAge[u][h] <= IDLE /\ openAge[u][h] <= MAX)

\* Ground truth, independent of the window check: u gave a factor for h recently enough,
\* and the window it opened is inside both limits.
Valid(u, h) ==
    /\ factorAge[u][h] # None
    /\ factorAge[u][h] <= MAX + TTL
    /\ openAge[u][h] # None
    /\ idleAge[u][h] <= IDLE
    /\ openAge[u][h] <= MAX

\* A privileged action (open a terminal, run, files...) by u on h.
Act(u, h) ==
    /\ WindowOpen(u, h)
    /\ idleAge' = [idleAge EXCEPT ![u][h] = 0]
    /\ bad' = (bad \/ ~Valid(u, h))
    /\ UNCHANGED <<grantAge, openAge, factorAge>>

Next ==
    \/ Tick
    \/ \E u \in Users, h \in Hosts : Factor(u, h) \/ Consume(u, h) \/ Act(u, h)

Spec == Init /\ [][Next]_vars

\* Safety: no privileged action under an expired or foreign grant.
NoActWithoutValidStepUp == ~bad

\* A window never belongs to a user or host that gave no factor for it.
NoForeignWindow == \A u \in Users, h \in Hosts : openAge[u][h] # None => factorAge[u][h] # None
=============================================================================
