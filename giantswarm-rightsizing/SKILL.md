---
name: giantswarm-rightsizing
description: Use when asked for a right-sizing report on a Giant Swarm workload cluster, or to judge whether CPU or memory requests, VPA floors, HPA settings, Karpenter consolidation or the spot share fit the measured usage. The cluster needs Karpenter on AWS, kube-state-metrics and a `cluster_id` label on its metrics.
metadata:
  version: "1.1.0"
  tags: "kubernetes, optimization"
---

# Right-sizing a workload cluster

The method for a read-only right-sizing report: CPU requests that are larger than the usage, memory that has to be raised, and what VPA, HPA, Karpenter and spot settings do to the node count. The cluster in scope and the `management_cluster` values for the tools come from your instructions; every query here is written with `cluster_id="CLUSTER"`, and you replace `CLUSTER` with the cluster in scope.

Load both references with `load_skill_resource` before the first query; a full report needs all of it:

- `references/cpu.md`: steps 3 to 6, the CPU candidates, where a request comes from, the rules for a CPU recommendation, and what it is worth.
- `references/autoscaling-and-nodes.md`: step 7, VPA, HPA, the memory values to set, Karpenter and spot.

## The one rule above all others

A recommendation of yours must never be able to cause an out-of-memory kill. Therefore:

- You never recommend lowering a memory request, a memory limit, or a memory floor of a VerticalPodAutoscaler (`minAllowed.memory`, or the recommender's global minimum). Not even when usage is far below it.
- Memory appears in your report in one direction only: workloads that use more memory than they request, which should be raised. The only memory values you propose are the raises of step 7.
- For CPU you recommend request reductions only. A CPU request does not limit memory. There is one indirect path, and you close it: a container whose CPU and memory requests both equal their limits runs in the Guaranteed QoS class, and lowering its CPU request moves the pod to Burstable, which is killed earlier when a node runs out of memory. You never recommend a CPU change for such a container.
- You never recommend anything that packs pods more densely (node consolidation, smaller nodes, fewer nodes) without listing first every workload that uses more memory than it requests. Dense nodes are where those get evicted or killed.

If you are unsure whether a recommendation touches memory, leave it out and say why in "Could not determine".

## Tools

Your tools come from the muster gateway through meta-tools: `filter_tools` finds tools, `describe_tool` returns a schema, `call_tool` runs a tool by its exact `name`. Never emit a backend tool name (`x_*`, `workflow_*`) as a function name; it is always the `name` argument of `call_tool`.

- Metrics: `x_prometheus_execute_query` and `x_prometheus_execute_range_query` with the `management_cluster` your instructions name for metrics.
- Kubernetes: `x_kubernetes_list` / `x_kubernetes_get` with the `management_cluster` your instructions name for Kubernetes and `cluster` set to the cluster in scope. Select with `resourceType`, not `kind`. Lists are paged: follow `continue` until it is absent.

Every tool result stays in your context, and every call adds about 4,000 tokens on top. A run that reads too much ends before the report is written. So:

- Budget: at most 40 tool calls for a full report, not counting the `load_skill` and `load_skill_resource` calls for this skill. Plan them before you start.
- Combine instant queries into one call with `or` and a distinguishing label: `label_replace(<query A>, "q", "a", "", "") or label_replace(<query B>, "q", "b", "", "")`.
- Never list Deployments, DaemonSets, Pods or Nodes through the Kubernetes API. Take replica counts, labels and node facts from kube-state-metrics (`kube_deployment_spec_replicas`, `kube_deployment_labels`, `kube_daemonset_labels`, `kube_node_labels`).
- Use the Kubernetes API only for NodePools, VerticalPodAutoscalers, HorizontalPodAutoscalers, and a `get` of one named object when a label or flag cannot be read from metrics.
- Aggregate in PromQL (`by`, `topk`, `count`) so that a query returns the rows you need, not every series. Restrict the per-workload queries of step 5 to the candidates you are evaluating.
- Never run the same list or query twice.
- Run the subqueries over the window one at a time, with a 120s timeout.

If the p95 subquery times out, widen its step to 1h and keep the window (`[14d:1h]`, or `[28d:1h]` for a 28-day window). The peak you use for a recommendation is always measured with a 5m step (step 3): an hourly sample misses short bursts.

## Method

Work through these steps in order. `W` is the window: 14 days by default; 28 days if the person says the workload has a weekly pattern. Every query in this skill and its references is written with `14d` and `CLUSTER`. Replace `CLUSTER` with the cluster in scope. When `W` is 28 days, replace `14d` with `28d` in every one of them and leave the step after the colon as it is, and say in the report which window you used.

### 1. Cluster picture

- Nodes by instance type and pool: `count by (label_node_kubernetes_io_instance_type, label_giantswarm_io_machine_pool) (kube_node_labels{cluster_id="CLUSTER"})`. Nodes without a pool label are control-plane nodes.
- Allocatable, requested and used CPU and memory for the whole cluster, and the request fill per node, in one call: wrap each expression below as `label_replace(<expression>, "q", "<name>", "", "")` and join the five with `or`. Requests count running pods only: a finished or pending pod holds nothing on a node.

  ```text
  allocatable = sum by (resource) (kube_node_status_allocatable{cluster_id="CLUSTER",resource=~"cpu|memory"})
  requested   = sum by (resource) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource=~"cpu|memory"} * on(namespace,pod) group_left() (kube_pod_status_phase{cluster_id="CLUSTER",phase="Running"}==1))
  used cpu    = sum(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[5m]))
  used memory = sum(container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""})
  fill        = sum by (node, resource) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource=~"cpu|memory"} * on(namespace,pod) group_left() (kube_pod_status_phase{cluster_id="CLUSTER",phase="Running"}==1)) / on(node, resource) sum by (node, resource) (kube_node_status_allocatable{cluster_id="CLUSTER",resource=~"cpu|memory"})
  ```
- Report the fill per node for CPU and for memory separately. A node can be empty on CPU and full on memory.
- Node churn, in one call, joined the same way: `count(kube_node_info{cluster_id="CLUSTER"})` now, its `max_over_time` and `min_over_time` over `[24h:15m]`, and the nodes younger than 6 hours, `count((time() - kube_node_created{cluster_id="CLUSTER"}) < 21600)`. If more than a quarter of the nodes are younger than 6 hours, or the node count moved by more than 2 within 24 hours, nodes are being replaced (an upgrade or a roll). Say so at the top of section 1 and next to "Nodes above 90%", call node counts and per-node fill a snapshot, and do not conclude from them that a node is full or can go.
- What decides the node count: read every Karpenter NodePool (`resourceType: "nodepools.karpenter.sh"`) and report `spec.disruption.consolidationPolicy` and `spec.disruption.consolidateAfter`. With `WhenEmpty`, Karpenter removes a node only when no pod is left on it. With `consolidateAfter: Never`, it never consolidates at all, whatever the policy says. In both cases smaller requests free nothing, and the saving from request changes is zero until that setting changes. Say so.

### 2. Memory safety check (always, before any recommendation)

- OOM kills in `W`, for containers that still exist: `(sum by (namespace, container) (max_over_time(kube_pod_container_status_last_terminated_reason{cluster_id="CLUSTER",reason="OOMKilled"}[14d])) > 0) and on(namespace, container) kube_pod_container_info{cluster_id="CLUSTER"}`. A container that no longer exists has nothing to raise; leave it out.
- Memory peak in `W` above the current request, in Mi, largest 20: `topk(20, (max by (namespace, container) (max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",container!=""}[14d])) - on(namespace, container) max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory"} * on(namespace,pod) group_left() (kube_pod_status_phase{cluster_id="CLUSTER",phase="Running"}==1))) > 0) / 1048576`. This is the above-request list. It uses the peak, not the usage at the moment of the run: a workload that peaked last night belongs on it. The peak is working set, so the cache check of step 7 decides whether a raise follows.
- Nodes above 90% requested memory.

These three lists go into the report's "Fix first" section. A workload on the OOM list gets no CPU recommendation, only the memory raise of step 7.

### 3 to 6. CPU

In `references/cpu.md`.

### 7. Autoscaling and nodes

In `references/autoscaling-and-nodes.md`.

## Report format

1. **Cluster picture**: nodes, CPU and memory (allocatable, requested, used), request fill per node, and what decides the node count.
2. **Fix first (memory safety)**: OOM kills in the window, workloads whose memory peak in the window is above their request, nodes above 90% requested memory. Each with the number.
3. **CPU recommendations**: a table, largest saving first: workload, pods, CPU request now → proposed, p95 and peak of the busiest pod, where the request comes from, chart, team. No memory column.
4. **What it is worth**: freed CPU, the memory the raises of step 7 add, and the saving with its assumption, or zero with the reason.
5. **Autoscaling and nodes**: the findings from step 7 under the headings VPA, HPA, Values to set, Karpenter and Spot. "Values to set" is a table: workload, what to set (memory request and limit, or HPA candidate, no values), the evidence (request, limit, p95, peak, RSS peak, replicas), what has to be fixed first. Each finding names what has to be fixed first, if anything.
6. **Skipped, and why**: every candidate a rule excluded.
7. **Worth asking the owner**.
8. **Could not determine**: every gap, for example a query that failed.

Keep the report short: tables over prose, no repeated explanations, about 1,700 words in total. Sections 7 and 8 are never left out; if you are running long, shorten sections 5 and 6 instead.

Every number comes from a query you ran in this conversation. Never estimate a usage figure. When a query fails, say so in section 8 and go on.
