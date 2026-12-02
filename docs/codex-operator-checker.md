# Current Codex operator evidence checker

For ADR 0028's staged credential, the current `check_evidence` command is the
historical [operator command](plans/handoffs/M8-N4-operator-commands.md)'s
function with the two exact changes below. The historical document remains
frozen; its unmodified checker is not the current publication acceptance rule.
Apply these changes to the separately reviewed procedure's `check_evidence`
function before selecting or packaging it. Other historical functions remain
historical; this supplement grants no host operation or live window.

1. In the embedded Python body, insert the following immediately before its
   existing `print(digest(EVIDENCE_DOMAIN, 1, json.loads(canonical_json(e))))`.
   This judges the same parsed `e` whose digest is printed, with no second
   file read. Schema 6 is the current default login/startup shape; explicit
   refresh schema 7 is not accepted by this default checker.

```python
from constructicon.substrate.executors.codex_lane import accepted_publication
require(LANE_SCHEMA == 6)
require(accepted_publication(e["publication"]))
```

2. Replace the three occurrences of `e["credential"]["mtime_changed"]` in
   that function with `e["publication"]["changed"]`. Login and refresh require
   published changed bytes; the denial control requires unchanged bytes.
   `credential.mtime_changed` remains measured telemetry.

The shared predicate also governs the lane verdict and production host's
sealed-qualification reader. It requires the exact publication shape, actual
booleans, durable publication, no failure stage, and consistent replacement and
change facts. A cleanup failure rejects even if publication was durable.
Older evidence is refused by its schema rather than relabeled. Fresh physical
host qualification remains a separate prerequisite.

`tests/test_m8_operator_commands.py` assembles these exact additions against
the frozen body and executes the resulting checker on producer evidence,
including its accepting paths, earlier schemas and failed publication facts.
