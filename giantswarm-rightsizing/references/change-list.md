# The change list

Part 4 ends with the change list: every value the report proposes, one per line, in a form a program can read. It is the last thing in the report. Before it comes "Since the last run" when the message that asked for the report holds the change list of an earlier run.

## Format

A fenced block whose info string is `rightsizing-changes`, with one JSON object per line and no other text inside. The first line is the header; every other line is one value to set:

```rightsizing-changes
{"cluster":"CLUSTER","skill":"1.7.0","window":"14d"}
{"key":"kube-system/DaemonSet/net-exporter/net-exporter","field":"cpu.request","now":"50m","proposed":"10m","pods":11,"from":"recommender minimum","part":"b","freed_cpu_m":440,"first":"","helmrelease":"operations-net-exporter","team":"cabbage"}
{"key":"kyverno/Deployment/kyverno-policy-reporter-ui/policy-reporter-ui","field":"memory.request","now":"8Mi","proposed":"20Mi","pods":1,"from":"chart","added_memory_mi":12,"first":"","helmrelease":null,"team":null}
```

- `skill` is the version of this skill, `window` the window `W` as written in the queries.
- `key` is `<namespace>/<owner kind>/<owner name>/<container>`, the owner as the report names it. A row that covers several owners gives one key with the owners sorted and joined by `+`, each as `<kind>/<name>`: `kube-system/DaemonSet/alloy-logs+Deployment/alloy-events+StatefulSet/alloy-metrics/config-reloader`. A row with a value always has its owners from the owner query of `cpu.md`.
- `field` is one of `cpu.request`, `memory.request`, `memory.limit`, `vpa.minAllowed.memory`.
- `now` and `proposed` are strings with the unit the report uses (`m` for CPU, `Mi` for memory). `now` is null for a VPA floor that is not set today.
- `pods` is the pods figure of the row.
- `from` is where the value is set: for a `cpu.request` line the column "where the request comes from" shortened to `chart`, `vpa floor`, `recommender minimum` or the words of the row; for a memory line `chart` or `vpa <name>`.
- `part` is `a` or `b` for a `cpu.request` line, as step 6 assigns the row; other lines have none.
- `freed_cpu_m` is on `cpu.request` lines only: `now` minus `proposed`, times `pods`, in millicores. `added_memory_mi` is on `memory.request` lines only: `proposed` minus `now`, times `pods`, in Mi.
- `first` is the mark of the column "what has to be fixed first" if it is `needs room first` or `fit not checked`, otherwise "".
- `helmrelease` and `team` are as in the row, null when not set.

Which lines:

- One line per value in section 3 and in the memory table of "Values to set", as written and corrected. A row with a request and a limit gives two lines. A VPA floor the row names as the thing to set gives a `vpa.minAllowed.memory` line of its own. A CPU row held by a VPA floor or the recommender minimum gives its `cpu.request` line only, with `from` saying which.
- No line for anything without a value: owner questions, conflicts, near-limit cases, HPA candidates, the workloads without a value in step 7. No value that the report does not give, and never a memory value below the current one.
- The sums of `freed_cpu_m` per part and of `added_memory_mi` are the figures of section 4. If the report proposes no value, the block holds the header line only.

## Since the last run

Only when the message that asked for the report holds a `rightsizing-changes` block of an earlier run for the same cluster.

Read the current value of each of its lines once, in one call after the Karpenter call of step 7, outside the budget of 40 calls, joined as in step 1 with `q` set to the line's number (the header is 0):

```text
cpu.request    = max(kube_pod_container_resource_requests{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="cpu"})
memory.request = max(kube_pod_container_resource_requests{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"})
memory.limit   = max(kube_pod_container_resource_limits{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"})
```

For a key with several owners, use `pod=~"OWNER1-.*|OWNER2-.*"`. A `vpa.minAllowed.memory` line takes its current value from the VPA list of step 7. Values come back in cores and bytes: convert them to `m` and `Mi` (Mi is 1048576 bytes).

Each earlier line is then one of:

- landed: the current value equals the earlier `proposed` or is beyond it in the same direction (CPU lower, memory higher). A landed `cpu.request` line freed the earlier `now` minus the current value, times the earlier `pods`; a landed `memory.request` line added the current value minus the earlier `now`, times the earlier `pods`.
- open: not landed, and this report proposes a value for the same key and field.
- dropped: not landed, and this report proposes nothing for that key and field. Give the reason the report has for it (a skip reason, a rule of step 7), else "not proposed in this run".
- not read: the call failed or was cut, or the line got no row (no pod now, or renamed). Read nothing from a missing row.

Write "Since the last run" after section 8: the counts of landed, open, dropped, new and not read, where new are the lines of this report without an earlier line; then one line per landed line, `key field: earlier now → current value`, with what it freed or added; the totals of freed CPU and added memory of the landed lines; and one line per dropped line with its reason. Open and new lines are not listed again. In the block, each line then also gets `"since":"new"` or `"since":"open"`.

Without an earlier block, write no "Since the last run" and no `since` field.
