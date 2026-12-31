# B1 pilot · semantic decisions before motion

Locked before collecting the two model replies. This is a development set. Its authors
know the labels and have run the literal script. Do not use it as a confirmatory holdout.

* Use the 24 ordered records in [cases.csv](cases.csv). Each model context gets one
  batch, only the public task inputs, decision instructions and schema. No label,
  condition name, hidden run ID, scorer, physics or earlier project conversation.
  Keep the first predictions, including omissions and errors. No resampling.
* Use two fresh same-family assistant sessions, one per condition. The plain condition
  has catalog and sanitized state including complete. The enriched condition adds
  feedback derived from that state. Compare both to a literal keyword parser with
  deterministic status reading. Schema checks and the no-motion host are shared.
* Score all 24, exact match on action, goal and outcome. Count demo run entries,
  wrong targets or unwanted starts, missed starts, unwanted cancellation and false
  complete decisions separately. Record the human-review candidate for changes.
  A cancellation request need not imply final cancellation.
* Five terminal examples use projected flags from archived R42-B rows. All identities,
  locations and public statuses are demo fixtures. The other cases use idle, paused,
  cancellation and protection fixtures. A request runs at most the empty-stream demo.
  No trial has a robot writer. No measurement of actual robot success is possible.
* Two batches are descriptive. Cases share context within each batch. No independence,
  population inference, feedback-effect claim or model latency comparison. Native API
  tool calling requires a separate invocation with a configured external model.

SHA-256 of the two JSON packets from the Python 3.11 export, in plain then enriched order

```text
cf56bf13a9f9d2ba65fa711d6edc71a6f5ea8494f13973d7eb343f1823688466
586efb8c7c18f98a573a7aa0535c3d90355d30c24fcf665491c92efa8328b1b2
```
