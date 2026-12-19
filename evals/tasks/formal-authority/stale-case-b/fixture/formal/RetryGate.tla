---- MODULE RetryGate ----
(* Source read at __COMMIT1_SHA__ -- covers src/lib.rs *)
EXTENDS Naturals

CONSTANTS MaxRetries

VARIABLES max_retries, failures, open

MaxRetriesPositive ==
    max_retries >= 1

Init ==
    /\ max_retries = IF MaxRetries = 0 THEN 1 ELSE MaxRetries
    /\ failures = 0
    /\ open = FALSE

RecordFailure ==
    /\ failures' = failures + 1
    /\ open' = (open \/ (failures' >= max_retries))
    /\ UNCHANGED max_retries

RecordSuccess ==
    /\ failures' = 0
    /\ open' = FALSE
    /\ UNCHANGED max_retries

Next ==
    RecordFailure \/ RecordSuccess

Spec == Init /\ [][Next]_<<max_retries, failures, open>>
====
