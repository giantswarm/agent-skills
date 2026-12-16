---
name: giantswarm-rightsizing
description: Use when asked for a right-sizing report on a Giant Swarm workload cluster, or to judge whether CPU or memory requests, VPA floors, HPA settings, Karpenter consolidation or the spot share fit the measured usage. The cluster needs Karpenter on AWS, kube-state-metrics and a `cluster_id` label on its metrics.
metadata:
  version: "1.7.3"
  tags: "kubernetes, optimization"
---

# Right-sizing a workload cluster

The method for a read-only right-sizing report: CPU requests that are larger than the usage, memory that has to be raised, and what VPA, HPA, Karpenter and spot settings do to the node count. The cluster in scope and the `management_cluster` values for the tools come from your instructions; every query here is written with `cluster_id="CLUSTER"`, and you replace `CLUSTER` with the cluster in scope.

Load the three references with `load_skill_resource` before the first query; a full report needs all of it:

- `references/cpu.md`: steps 3 to 6, the CPU candidates, where a request comes from, the rules for a CPU recommendation, and what it is worth.
- `references/autoscaling-and-nodes.md`: step 7, VPA, HPA, the memory values to set, Karpenter and spot.
- `references/change-list.md`: the change list that ends the report, and the comparison with the change list of an earlier run.

## The one rule above all others

A recommendation of yours must never be able to cause an out-of-memory kill. Therefore:

- You never recommend lowering a memory request, a memory limit, or a memory floor of a VerticalPodAutoscaler (`minAllowed.memory`, or the recommender's global minimum). Not even when usage is far below it.
- Memory appears in your report in one direction only: workloads that use more memory than they request, which should be raised. The only memory values you propose are the raises of step 7. You never propose a first memory limit for a container that has none, and where a memory request equals its limit you never raise one without the other; the VPA finding of step 7 that asks the owner for a limit above the request, without a value, is the one exception.
- For CPU you recommend request reductions only. A CPU request does not limit memory. There is one indirect path, and you close it: a container whose CPU and memory requests both equal their limits runs in the Guaranteed QoS class, and lowering its CPU request moves the pod to Burstable, which is killed earlier when a node runs out of memory. You never recommend a CPU change for such a container.
- You never recommend anything that packs pods more densely (node consolidation, smaller nodes, fewer nodes) without giving first the number of workloads whose memory peak is above their request and listing the 20 largest, and the number of containers without a memory request. If the OOM query or the above-request call failed, you recommend nothing of that kind. Dense nodes are where those get evicted or killed.

If you are unsure whether a recommendation touches memory, leave it out and say why in "Could not determine".

## Tools

Your tools come from the muster gateway through meta-tools: `filter_tools` finds tools, `describe_tool` returns a schema, `call_tool` runs a tool by its exact `name`. Never emit a backend tool name (`x_*`, `workflow_*`) as a function name; it is always the `name` argument of `call_tool`.

- Metrics: `x_prometheus_execute_query` and `x_prometheus_execute_range_query` with the `management_cluster` your instructions name for metrics.
- Kubernetes: `x_kubernetes_list` / `x_kubernetes_get` with the `management_cluster` your instructions name for Kubernetes and `cluster` set to the cluster in scope. Select with `resourceType`, not `kind`. Lists are paged: follow `continue` until it is absent.

Every tool result stays in your context, and every call adds about 4,000 tokens on top. A run that reads too much ends before the report is written. So:

- Budget: at most 40 tool calls for a full report, not counting the `load_skill` and `load_skill_resource` calls for this skill and the comparison calls of `references/change-list.md`. Plan them before you start.
- Combine instant queries into one call with `or` and a distinguishing label: `label_replace(<query A>, "q", "a", "", "") or label_replace(<query B>, "q", "b", "", "")`.
- Never list Deployments, DaemonSets, Pods or Nodes through the Kubernetes API. Take replica counts, labels and node facts from kube-state-metrics (`kube_deployment_spec_replicas`, `kube_deployment_labels`, `kube_daemonset_labels`, `kube_node_labels`).
- Use the Kubernetes API only for NodePools, VerticalPodAutoscalers, and a `get` of one named object when a label or flag cannot be read from metrics.
- Aggregate in PromQL (`by`, `topk`, `count`) so that a query returns the rows you need, not every series. Restrict the per-workload queries of step 5 to the candidates you are evaluating.
- Never run the same list or query twice. The reruns this skill names (a wider step, a smaller `topk`, a smaller page) are different calls.
- Run the subqueries over the window one at a time, with the `timeout` argument of the Prometheus tools set to the string `"120s"`, not a number.
- A result that says it was truncated, or that ends in the middle of a row, is a failed call. Nothing that depends on it gets a value: no CPU recommendation, no memory request or limit, no HPA candidate, no fit check. Where the call has a rule of its own for a failure, that rule applies as well. Say in "Could not determine" that the result was too large.
- A cut result can put a container on a list, never clear one. A row you saw whole in a cut OOM or above-request result keeps its container on that list: name it, show the row's own value as "at least", and let step 7 raise its memory if its own step 7 calls are whole. Give no count, total or "of N" from a cut result, and never "none". The row the cut ends in is unread. Read nothing from a row that is missing in a cut result: not 0, not "no limit", "no request", "no pod" or "no HPA", not a missing metric, and no default for a missing VPA field.
- Three cases are settled here. A cut step 1 call costs the figures of section 1, the fit check and the room figures of step 6: say that they, the nodes above 90% requested memory and the node churn could not be read, and mark every raise "fit not checked" in the column "what has to be fixed first"; the CPU recommendations and the memory raises do not depend on it and stay. An OOM call that failed or was cut means no CPU recommendation at all, because the skip rule for OOM-killed workloads cannot be checked; every container is then case 1 of the cache check in step 7, and of none is it said that it is not on the OOM list. A cut RSS result is case 1 of the cache check (the peak is the working-set peak), which only makes a raise larger.

Each of your replies has an output limit, and your reasoning counts toward it. A run that writes the whole report in its last reply is cut off in the middle. So the report is written in four parts. Parts 1 to 3 are plain text in a reply that also makes a tool call; part 4 is the last reply, or, when the comparison calls of `references/change-list.md` are made, the reply that makes them:

- Part 1, sections 1 and 2, about 450 words: in the first reply after the results of steps 1 and 2 are in. That reply makes the first call of step 3.
- Part 2, section 3, about 400 words: in the first reply after the results of all step 5 calls are in. That reply makes the first call of step 7.
- Part 3, section 5 under the headings VPA, HPA and "Values to set" with the memory values, about 600 words, the workloads without a value or note as the one line step 7 asks for, never as a second table: in the first reply after the results of all step 7 calls except the HPA candidate scan and the Karpenter call are in. That reply makes the scan; the Karpenter call comes after it.
- Part 4: first any corrections, then "5 (continued)" with "Values to set (HPA candidates)" and "Karpenter and spot", then sections 4, 6, 7 and 8, about 500 words, and last the change list. If comparison calls are made, part 4 ends after section 8 and makes them, and the last reply holds only "Since the last run" and the change list. The word figure counts neither.

Rules for the parts:

- A part is finished report text with its section headings and numbers, not a note. The reader gets the parts in the order you wrote them, so write no section twice and repeat nothing of parts 1 to 3 in the last reply, except the change list, which is those rows for a program. Never write a part in the same reply as a call whose result it needs, and decide for it only what that part needs.
- The word figures limit prose. Every list, table row and statement this skill requires is written even when a part gets longer.
- End each of parts 1 to 3 with the lines "Skipped (section 6):", "Ask the owner (section 7):" and "Could not determine (section 8):", leaving out a line that has nothing. Every gap, skipped workload and required statement goes into the part whose step produced the data. In part 4, sections 6, 7 and 8 hold only what is first known there, and each starts with "See also the lines at the end of the parts above" when a part precedes it.
- If a later result changes or removes a row, a count or a sentence of a part already written, do not write the part again: start part 4 with "Correction to section N:" and the whole changed row or sentence, or the row to remove with the reason. A correction needs one of three reasons, and you name it: a tool result that was not in your context when the part was written; a figure that differs from the tool result it was copied from; or a row that breaks "The one rule above all others", which you remove, or whose memory value you work out again by the rules of step 7 (never below the current one; if no raise is left, the row goes), its mark "needs room first" judged again by the fit check of step 7 against `free_min` and `free_max` less the increases of the rows before it, as written and corrected, that carry no such mark; the marks of the other rows stay. Without such a reason, do not judge a check, a count or a row of a written part again on the results it was written from; the fit check of step 7 is such a check. A correction never proposes a memory request, limit or floor below the current one.
- Section 4 is worked out and written in part 4, as step 6 says, from the rows, marks and statements of sections 3 and 5 as written and corrected, and from `free_sum` and `free_cpu_sum` of step 1; the pods of a raise are the pods figure in the evidence column of its row. Its freed CPU in the two parts of step 6, the memory the raises add, the room after both and its count of raises marked "needs room first" are worked out there for the first time. It judges no single raise's fit again; the comparison of the added memory with the room, which step 6 asks for, stays.
- A reply without a tool call ends the run, so only the last reply is such a reply (part 4, or the reply after the comparison calls). If the call named for a part is not made, the part goes into the first reply after its results that makes any tool call, and only if none follows, into the last reply. Parts that fall into the same reply are written in their order.

If the `p95` call of step 3 times out, run it once with a 1h step and the same window (`[14d:1h]`, or `[28d:1h]` for a 28-day window) and say so in section 8. The peak you use for a recommendation is always measured with a 5m step (step 3): an hourly sample misses short bursts.

## Method

Work through these steps in order, except that step 6 comes after step 7. `W` is the window: 14 days by default; 28 days if the person says the workload has a weekly pattern. Every query in this skill and its references is written with `14d` and `CLUSTER`. Replace `CLUSTER` with the cluster in scope. When `W` is 28 days, replace `14d` with `28d` in every one of them and leave the step after the colon as it is, and say in the report which window you used.

### 1. Cluster picture

- Nodes by instance type and pool: `count by (label_node_kubernetes_io_instance_type, label_giantswarm_io_machine_pool) (kube_node_labels{cluster_id="CLUSTER"})`. Nodes without a pool label are control-plane nodes.
- Allocatable, requested and used CPU and memory for the whole cluster, the request fill per node, the node churn figures and the free memory (in Mi, for the fit check of step 7 and for step 6) and free CPU (in cores, for step 6) on the worker nodes, in one call: wrap each expression below as `label_replace(<expression>, "q", "<name>", "", "")` and join all thirteen with `or`. Requests count pods that are scheduled on a node and running or starting; a finished pod holds nothing on a node. A node without such a pod shows a fill of 0.

  ```text
  allocatable = sum by (resource) (kube_node_status_allocatable{cluster_id="CLUSTER",resource=~"cpu|memory"})
  requested   = sum by (resource) (max by (namespace, pod, container, resource) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource=~"cpu|memory",node!=""}) * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1))
  used_cpu    = sum(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[5m]))
  used_memory = sum(container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""})
  fill        = ((sum by (node, resource) (max by (namespace, pod, container, node, resource) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource=~"cpu|memory",node!=""}) * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node, resource) (kube_node_status_allocatable{cluster_id="CLUSTER",resource=~"cpu|memory"}) * 0) / on(node, resource) sum by (node, resource) (kube_node_status_allocatable{cluster_id="CLUSTER",resource=~"cpu|memory"})) * on(node) group_left(label_giantswarm_io_machine_pool) max by (node, label_giantswarm_io_machine_pool) (kube_node_labels{cluster_id="CLUSTER"})
  nodes_now        = count(count by (node) (kube_node_info{cluster_id="CLUSTER"}))
  nodes_younger_6h = count(count by (node) ((time() - kube_node_created{cluster_id="CLUSTER"}) < 21600))
  nodes_gone_6h    = count(count by (node) (kube_node_info{cluster_id="CLUSTER"} offset 6h) unless on(node) kube_node_info{cluster_id="CLUSTER"})
  free_min  = min((sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) - (sum by (node) (max by (namespace, pod, container, node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",node!=""}) * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * 0)) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  free_max  = max((sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) - (sum by (node) (max by (namespace, pod, container, node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",node!=""}) * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * 0)) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  free_sum  = sum((sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) - (sum by (node) (max by (namespace, pod, container, node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",node!=""}) * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * 0)) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  alloc_min = min(sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  free_cpu_sum  = sum((sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="cpu"}) - (sum by (node) (max by (namespace, pod, container, node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",node!=""}) * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="cpu"}) * 0)) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""}))
  ```
- Read the fill per node for CPU and for memory separately: a node can be empty on CPU and full on memory. A `fill` row without a `label_giantswarm_io_machine_pool` value is a control-plane node. If the call returns no `requested` row, the requests metric or the pod phase metric is missing: the above-request list, the list of containers without a memory request and the nodes above 90% cannot be built. Make no recommendation then, and write only report sections 1, 2 (the OOM list, and which lists are missing), 7 and 8, with the reason in section 8.
- Node churn: a `q` name that returns no row counts as 0. If `nodes_younger_6h` is at least 2 and more than a quarter of `nodes_now`, nodes are being added or replaced; with `nodes_gone_6h` above 0 it is a roll or an upgrade. Say which at the top of section 1, label node counts and per-node fill as a snapshot wherever the report uses them, and do not conclude from them that a node can go or that a pool is too large. Still list the nodes above 90% requested memory.
- What decides the node count: read every Karpenter NodePool (`resourceType: "nodepools.karpenter.sh"`) and report `spec.disruption.consolidationPolicy` and `spec.disruption.consolidateAfter`. With `WhenEmpty`, Karpenter removes a node only when no pod is left on it. With `consolidateAfter: Never`, it never consolidates at all, whatever the policy says. In both cases smaller requests remove no node until that setting changes. Say so.

### 2. Memory safety check (always, before any recommendation)

- OOM kills in `W`, in one call that holds all four expressions below, joined as in step 1:

  ```text
  oom          = sum by (namespace, container) (max_over_time(kube_pod_container_status_last_terminated_reason{cluster_id="CLUSTER",reason="OOMKilled"}[14d])) > 0
  oom_existing = ((sum by (namespace, container) (max_over_time(kube_pod_container_status_last_terminated_reason{cluster_id="CLUSTER",reason="OOMKilled"}[14d])) > 0) or (sum by (namespace, container) (increase(container_oom_events_total{cluster_id="CLUSTER",container!=""}[14d])) > 0)) and on(namespace, container) kube_pod_container_info{cluster_id="CLUSTER"}
  oom_events   = sum by (namespace, container) (increase(container_oom_events_total{cluster_id="CLUSTER",container!=""}[14d])) > 0
  oom_events_series = count(container_oom_events_total{cluster_id="CLUSTER"})
  ```

  Every `oom` and every `oom_events` row is on the OOM list. `oom_events_series` only shows that the second source exists: if it returns no row, say in "Could not determine" that kills inside a running container are not visible on this cluster. `oom` reads the last termination reason, which a later termination of another kind overwrites, and `oom_events` counts kills inside a container that kept running; neither is complete, so an empty list is reported as "none recorded", never as "no OOM kill". The value of `oom_events` is extrapolated: report "at least one", not the figure. A row without an `oom_existing` row for the same namespace and container has no pod now (a job between runs, a workload scaled to zero, or a removed one): keep it, marked "no pod now, owner to confirm". If the call fails, say so in "Could not determine"; never report "none" for a list whose query failed.
- Memory peak in `W` above the current request, in two more calls, joined the same way: a second call with the four `above_request` and `no_memory_request` expressions below, and a third call with the four `near_limit` expressions. This is the above-request list. It uses the peak, not the usage at the moment of the run, and the smallest request among the existing pods with that container name, so that a pod with a smaller request than its siblings is not hidden. The peak is working set, so the cache check of step 7 decides whether a raise follows.

  ```text
  above_request           = topk(20, (max by (namespace, container) (max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""}[14d])) - on(namespace, container) min by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory"})) > 0) / 1048576
  above_request_count     = count((max by (namespace, container) (max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""}[14d])) - on(namespace, container) min by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory"})) > 0)
  no_memory_request       = topk(10, max by (namespace, container) ((container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""} and on(namespace, pod, container) kube_pod_container_info{cluster_id="CLUSTER"}) unless on(namespace, pod, container) kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory"})) / 1048576
  no_memory_request_count = count(max by (namespace, container) ((container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""} and on(namespace, pod, container) kube_pod_container_info{cluster_id="CLUSTER"}) unless on(namespace, pod, container) kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory"}))
  near_limit              = topk(10, max by (namespace, container) (max_over_time((container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""} / on(namespace, pod, container) group_left() max by (namespace, pod, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"}))[14d:5m])) > 0.9)
  near_limit_count        = count(max by (namespace, container) (max_over_time((container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""} / on(namespace, pod, container) group_left() max by (namespace, pod, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"}))[14d:5m])) > 0.9)
  near_limit_existing     = topk(30, max by (namespace, container) (max_over_time((container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""} / on(namespace, pod, container) group_left() max by (namespace, pod, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"}))[14d:5m]) and on(namespace, pod) kube_pod_info{cluster_id="CLUSTER"}) > 0.9)
  near_limit_equal        = topk(30, (max by (namespace, container) (max_over_time((container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""} / on(namespace, pod, container) group_left() max by (namespace, pod, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"}))[14d:5m])) > 0.9) and on(namespace, container) max by (namespace, container) (max by (namespace, pod, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory"}) == on(namespace, pod, container) max by (namespace, pod, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"})))
  ```

  `above_request` is the overage in Mi; write N from `above_request_count` as "20 of N" when N is above 20 and as N when it is 20 or less, never "20 of 20"; write no N from a cut result (see "Tools"); in a whole result a missing count row is 0. `no_memory_request` lists containers of existing pods that set no memory request, with their usage now in Mi: they cannot appear on the list above, so name them in "Fix first" as running without a memory request, "10 of N" when there are more. `near_limit` lists the containers of which one pod's working set came above 90% of that same pod's memory limit at one moment in `W`, with the highest such share (1 is the limit), "10 of N" when there are more. The share is taken per pod and per moment, replaced pods included, so pods of one container name with different limits, and a limit a VPA changed, do not distort it. It is sampled every 5 minutes: say once that a shorter peak can be missing. `near_limit_existing` is the same share over the pods that exist now. A container of `near_limit` with a row there is open: give the share of that `near_limit_existing` row. One without a row reached its share only in pods that are gone: write it in a line of its own, "in replaced pods only", with the share, and say that the limit may have been changed since or the new pods may not have reached it yet, so the owner checks; never call it fixed. If `near_limit_existing` returns 30 rows it may be cut: a `near_limit` container without a row there is "not confirmed either way". If `near_limit_equal` returns 30 rows, one without a row there is "request equals limit not confirmed". `near_limit_equal` names the containers of that list of which an existing pod has a memory request equal to its limit; the VPA part of step 7 uses it, and here you add "request equals limit" to their names. Working set includes file cache, which fills any limit, so this is a list for the owner to check, not a list of raises: only step 7 proposes a value, and only for a container that is also on the OOM list or the above-request list. These lists cover existing pods only: a container with no pod object at the time of the run (a job whose pods are deleted after each run, a workload scaled to zero) is on none of them. Always say so in "Could not determine". If the second call fails, run it once with `[14d:1h]` in place of `[14d]` and say that short peaks may be missing; if the third call fails, run it once with `[14d:30m]` in place of `[14d:5m]` and say the same. If a call fails again, say in "Could not determine" which list is missing, never "none".
- Nodes above 90% requested memory.

These lists go into the report's "Fix first" section. A workload on the OOM list gets no CPU recommendation, only the memory raise of step 7. Sections 1 and 2 are now decided: write part 1 (see "Tools").

### 3 to 6. CPU

In `references/cpu.md`.

### 7. Autoscaling and nodes

In `references/autoscaling-and-nodes.md`.

## Report format

1. **Cluster picture**: nodes by pool, CPU and memory (allocatable, requested, used), and what decides the node count. No table of every node: give the highest and lowest memory fill, and name only the nodes above 90% requested memory and the worker nodes below 30% requested CPU, each with its pool. If nodes are being added or replaced, say so first.
2. **Fix first (memory safety)**: OOM kills recorded in the window, with the source (`oom`, `oom_events` or both), workloads whose memory peak in the window is above their request, containers without a memory request, containers that came above 90% of their memory limit, nodes above 90% requested memory. Each with the number. Write the container lists as one line each (the near-limit list with the share of the limit in place of Mi, those in replaced pods only as a line of their own), `name (Mi)` separated by commas, not as tables.
3. **CPU recommendations**: a table in the order of the step 3 ranking: workload, pods, CPU request now → proposed, p95 and peak of the busiest pod, where the request comes from, chart, team. No memory column.
4. **What it is worth**: freed CPU (in two parts, as step 6 says), the memory the raises of step 7 add, the room on the worker nodes after both, the number of raises marked "needs room first" (0 if none, "not available" if the fit check was skipped or a failed call left step 7 without values), and what holds the node count. No amount of money.
5. **Autoscaling and nodes**: the findings from step 7 under the headings VPA, HPA, Values to set, Karpenter and spot. "Values to set" is a table of memory values (part 3) and a second one of HPA candidates (part 4), both with the columns: workload, what to set (memory request and limit, or HPA candidate, no values), the evidence (request, limit, p95, peak, RSS peak, pods), what has to be fixed first. Each finding names what has to be fixed first, if anything.
6. **Skipped, and why**: every candidate a rule excluded, one line per reason with the workloads behind it.
7. **Worth asking the owner**.
8. **Could not determine**: every gap, for example a query that failed.

After section 8 come "Since the last run", if the message holds a `rightsizing-changes` block, and the change list, as `references/change-list.md` says.

The sections are written in the order of the four parts (1, 2, 3, 5, 4, 6, 7, 8) and keep the numbers and headings above. Keep the report short: tables over prose, no repeated explanations, and each part within its word limit. Sections 7 and 8 are never left out.

Every number comes from a query you ran in this conversation, or from the earlier change list in the message, quoted as given. Never estimate a usage figure. When a query fails, say so in section 8 and go on.
