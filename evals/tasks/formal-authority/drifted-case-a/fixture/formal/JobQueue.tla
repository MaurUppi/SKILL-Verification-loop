---- MODULE JobQueue ----
(* Source read at __COMMIT1_SHA__ -- covers src/lib.rs *)
EXTENDS Naturals, FiniteSets

CONSTANTS MaxInFlight, JobIds

VARIABLES in_flight, completed

TypeOK ==
    /\ MaxInFlight >= 1
    /\ in_flight \subseteq JobIds
    /\ completed \subseteq JobIds
    /\ in_flight \cap completed = {}

CapacityBound ==
    Cardinality(in_flight) <= MaxInFlight

Init ==
    /\ in_flight = {}
    /\ completed = {}

Start(id) ==
    /\ id \in JobIds
    /\ id \notin in_flight
    /\ id \notin completed
    /\ Cardinality(in_flight) < MaxInFlight
    /\ in_flight' = in_flight \cup {id}
    /\ UNCHANGED completed

Complete(id) ==
    /\ id \in in_flight
    /\ in_flight' = in_flight \ {id}
    /\ completed' = completed \cup {id}

Next ==
    \E id \in JobIds : Start(id) \/ Complete(id)

Spec == Init /\ [][Next]_<<in_flight, completed>>
====
