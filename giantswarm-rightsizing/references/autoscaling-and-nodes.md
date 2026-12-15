# Autoscaling and nodes: step 7

Part of the `giantswarm-rightsizing` skill; `W`, the tool rules and the rule above all others are in its `SKILL.md`. Replace `CLUSTER` with the cluster in scope.

These are findings for the owner of the cluster; only "Values to set" proposes memory values and HPA candidates. Report each finding with its number, and never recommend a change that lowers memory.

**VPA**
- The VPAs are read once, in step 4, with the list tool: `resourceType: "verticalpodautoscalers"`, `allNamespaces: true`, `fullOutput: true`, `limit: 10`, then again with the returned `continue` value until none comes back, at most 6 calls in all. If a page comes back truncated, read that page once more with `limit: 5` and the same `continue` value (none for the first page) and go on from there with `limit: 5`, within the same 6 calls; if it is cut again, its VPAs and all later ones are unread. Do not `get` single VPAs, and do not repeat the objects in the report. From each take `spec.targetRef`, `spec.updatePolicy.updateMode` (missing means `Auto`), per entry of `spec.resourcePolicy.containerPolicies` the `containerName` (`*` is every container), `mode` (`Off` takes that container out of the VPA), `controlledResources` (missing means CPU and memory), `controlledValues`, `minAllowed` and `maxAllowed`, and from `status.recommendation.containerRecommendations` the `target` and `uncappedTarget`. Report the count by mode. If a `continue` value is left after the last call, or VPAs are unread after a cut, say that more VPAs exist that you did not read (with the number if the response gives it), that one of them may control a workload, and that "no VPA" in the CPU table, in the HPA candidates and under "Values to set" is unconfirmed: add "VPAs unread: a VPA may control this" to the column "what has to be fixed first" of every memory raise, next to any other marker there.
- For each VPA that targets a CPU candidate from step 3: is the CPU request held up by `minAllowed.cpu` or by the recommender's minimum? Report the floor, the usage and how many pods it applies to. For `minAllowed.cpu` also give the value the data supports (the step 5 value). For the recommender's minimum give no new value for the flag: the CPU table row carries what the workload needs (see step 4 in `cpu.md`).
- Memory floors are reported as they are and never recommended down.
- For each `near_limit_equal` row of step 2 that has a `near_limit_existing` row and that a VPA controls (update mode not `Off`, a container policy for it that is not `mode: Off`, memory in `controlledResources`, `controlledValues` not `RequestsOnly`): the VPA keeps the ratio between request and limit of the pod template, here 1, so the limit is the request the VPA sets, and a peak above its target hits the limit. Report the container, its share from `near_limit`, the VPA target and that the kill risk comes from the ratio, not from the target. What the owner changes is the memory limit in the chart, to a value above the request there; the VPA then keeps that ratio. Give no value, propose no request, and never a lower request or floor. A row no VPA you read controls gets no such finding; if VPAs are unread, say "request equals limit, VPA not confirmed" for it.

**HPA**
- List the HPAs with minimum, maximum and the range of replicas actually used in `W`, as the first call of step 7:
  `kube_horizontalpodautoscaler_spec_min_replicas`, `kube_horizontalpodautoscaler_spec_max_replicas`, `max_over_time` / `min_over_time` of `kube_horizontalpodautoscaler_status_current_replicas` over `W`, and `max by (namespace, horizontalpodautoscaler, metric_name, metric_target_type) (kube_horizontalpodautoscaler_spec_target_metric{cluster_id="CLUSTER"})` for what each HPA scales on. Do not `get` HPAs.
- Flag an HPA that never left its minimum in `W` and has a minimum above 2: the minimum may be too high. Never recommend a minimum below 2.
- Flag a workload where an HPA scales on CPU (a target metric row with `metric_name="cpu"`) and a VPA also controls CPU: the two work against each other. For an HPA without a target metric row, say that what it scales on was not read; never "no conflict". Do not suggest removing a VPA that controls memory.

**Values to set**

Where the data supports it, give the memory value to set. A person applies these; you never do. Extra queries allowed here: the two memory peaks, the requests and limits call below, the owner query of `cpu.md`, and the per-owner call. The owner query of `cpu.md` already covers the names of this step if you included them there; run it again only for names it did not cover. A namespace and container name with more than one owner is split with the per-owner call below; propose nothing for an owner other than a Deployment, StatefulSet or DaemonSet, or for a name with no pod now (no `pods` row in the call below); for those, report the OOM kill or the peak and the owner kind, and give no value. A name without a `pods` row has no running or starting pod: take its owner from the owner query if that has a row for it (a failed or finished pod still has one), otherwise write "owner unknown". If no workload meets a rule, say "none"; never stretch a rule.

Requests and limits, one call joined as in step 1, in Mi, restricted to the workloads you evaluate:

```text
req_min = min by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
req_max = max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
lim_max = max by (namespace, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
pods    = count by (namespace, container) (kube_pod_container_info{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1))
limits_series = count(kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"})
```

If `limits_series` returns no row, the limits metric is missing and a limit cannot be seen: propose no memory value at all and say so in section 8.

Per-owner call, for a container name that several workloads share (at most 3 names and 6 owners in all, largest overage first). A shared name gets a request or a limit only if every one of its owners was in this call; otherwise it gets neither: report its OOM kill or peak with "owners not split", because its figures mix several workloads. One call joined as in step 1, with `q` set to `NS/NAME/OWNER figure`, the figure being one of `peak`, `rss`, `req_min`, `req_max`, `lim_max`, `pods`, for example `kube-system/alloy/alloy-logs peak`. `NS`, `NAME` and `OWNER` are single values, `OWNER` the workload name from the owner query. In `q` write the owner name as it is; in the queries write every dot in it as `[.]`. For each owner:

```text
peak    = max(max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*"}[14d])) / 1048576
rss     = max(max_over_time(container_memory_rss{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*"}[14d])) / 1048576
req_min = min(kube_pod_container_resource_requests{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"}) / 1048576
req_max = max(kube_pod_container_resource_requests{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"}) / 1048576
lim_max = max(kube_pod_container_resource_limits{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"}) / 1048576
pods    = count(kube_pod_container_info{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*"} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1))
```

The pod name pattern assumes pods are named after their workload. If one owner's name followed by a dash is the start of another workload's name in that namespace (`app` and `app-worker`), the figures mix: propose nothing for that container name and say so. If an owner has no `peak` or no `req_min` row, propose nothing for it. Otherwise treat each owner as its own row from here on; an owner whose peak is not above its `req_min` leaves the above-request list, and say that the list entry came from a shared container name. The OOM list has no owner: if the container name is on it, every owner counts as OOM-killed.

*Memory values, raise only.* For the workloads on the OOM list and the above-request list (at most 20, a workload on both lists counted once: the OOM list first, then the above-request list by largest overage), except static control-plane pods, which stay in "Fix first" without a value. Name every workload you did not evaluate because of the cap. Only a workload that gets a value, or a note that its owner has to act on, is a row of the table; write the others as one line under it, `name (reason)` separated by commas, and not again in the "Skipped (section 6):" line.
- Peak of the busiest pod over `W`: `max by (namespace, container) (max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d]))`. If it fails, propose nothing here and say so in section 8.
- Cache check: run the same query on `container_memory_rss` (RSS peak). Working set counts file cache and shared memory; RSS does not. File cache grows with the limit and the kernel frees it before an OOM kill, but shared memory and memory-backed volumes (`emptyDir` with `medium: Memory`, a database buffer) are never freed, and these metrics cannot tell the two apart. So never call the difference "cache" as a fact: call it "file cache or shared memory, owner to confirm". The check applies only to a container that is not on the OOM list. Take the first case that matches:
  1. No RSS row, the RSS query failed, or pods of the container run with different requests (`req_min` below `req_max`): the peak is the working-set peak.
  2. RSS peak not above `req_min`: propose no request and no limit.
  3. RSS peak above `req_min`: the peak for the rules below is the smaller of the working-set peak and 1.2 times the RSS peak.

  For a container the check applies to, show both peaks whenever there is an RSS row, and add these notes, each with its own condition; "the value" is the proposed request or, without one, the largest current request. A container without a memory request gets none of them, and without an RSS row only the first is given:
  - Working-set peak above the value: say that the kubelet counts the working set when it picks pods to evict from a node under memory pressure.
  - Working-set peak above the value and above 1.2 times the RSS peak: say what the owner has to rule out.
  - The container has a limit, you propose no new limit, and the working-set peak is above 90% of `lim_max` and above 1.2 times the RSS peak: say that it sits at that share of its limit and is close to a kill if the part above RSS is shared memory. Do not raise the limit for this alone: file cache fills any limit.

  For a container on the OOM list the peak is always the working-set peak, and none of these notes is given. If `oom_events_series` of step 2 returned no row, say under the table that kills inside a running container are not visible, so "not on the OOM list" is weaker on this cluster.
- Proposed memory request = the larger of the current request and the peak, in Mi (bytes ÷ 1048576). If the peak is the larger, round it up to a multiple of 10Mi when it is below 100Mi, otherwise of 50Mi; a current value is kept as it is. Never a value below the current request. "Current request" is the largest over pods. If the peak is above the smallest request but not above the largest, propose no request and say that pods of this container run with different requests, with both values; the limit rule below still applies. If the container has no memory request, propose nothing and say so.
- Only a container that has a memory limit gets a limit proposal (no row in the limits query means no limit; never propose a first one). If it was OOM-killed, or the proposed request (the peak, where the different-requests rule left no proposed request) is above 80% of the limit, propose a limit: the larger of the current limit and the headroom value, the latter rounded up like the request by its own size. The headroom value is twice the peak for a peak up to 1024Mi; above that it is the larger of peak + 1024Mi and peak × 1.3. If an OOM-killed container's limit is already at least the headroom value, propose no limit and say that the data in `W` does not explain the kill. Never a value below the current limit. If request and limit are equal now, propose that limit as the request too, so that the QoS class stays. Say once under the table that a sampled peak can be below the usage at the kill, and that the OOM flag stays set while the pod lives, so the kill can be older than `W`.
- If a VPA with an update mode other than `Off`, a container policy for it that is not `mode: Off`, and memory in `controlledResources` controls it, the change is that VPA's `minAllowed.memory`, raised to the proposed request, and its `maxAllowed.memory` if that is lower. If request and limit are equal now, say that the limit has to rise to the same value too.
- Fit check, with `free_min`, `free_max`, `free_sum` and `alloc_min` of step 1 (memory not yet requested on the fullest worker node, on the emptiest, on all together, and the smallest worker's allocatable memory). It is a rough check that only sets the order of the work: it knows nothing of taints, node selectors, control-plane nodes, the other containers of a pod or further replicas, so "fits" means "may fit". Judge the raises in the order of the table; the increase is the proposed request minus the current one, per pod:
  - A Deployment starts its new pod before the old one goes, so the whole proposed request must be at most `free_max`.
  - A DaemonSet or StatefulSet pod returns to where it ran, and you do not know how full that node is: the increase must be at most `free_min`.
  - After a raise that fits, subtract its increase from both `free_min` and `free_max` before judging the next one; the subtraction errs towards "needs room first".

  Mark a raise that does not fit as "needs room first" in the column "what has to be fixed first": the pod stays pending until Karpenter adds a node or other pods move, and for a DaemonSet a new node does not help the node that is full. Keep the value: the raise is still right, only its order changes. A proposed request above `alloc_min` fits on no node of that size: say so, and for a DaemonSet propose nothing. Say under the table when a proposed limit is above `alloc_min`, and that the figures cover only worker nodes that carry the pool label. If step 1 returned no `free_min` row (no node carries the pool label), skip the fit check and say so in section 8. If step 1 found that nodes are being added or replaced, say that the fit figures are a snapshot.
- Do not propose or suggest a new VPA for memory: it acts on every container of a pod and can lower the memory of one it does not name.
- Add up the increases, each times its `pods`, and compare the total with `free_sum`; if step 1 returned no `free_sum` row, give the total without the comparison and say so in section 8. It counts pods on control-plane nodes too, while `free_sum` covers worker nodes only, so it errs towards "does not fit". Never say from it that everything fits. The total, the comparison and the number of raises marked "needs room first" are section 4: work them out in part 4, as step 6 says, not in part 3.

*No new VPA for CPU.* Do not propose or suggest one: the CPU table value already covers the busiest pod's peak. A change to an existing VPA's CPU floor stays in the CPU table.

*HPA candidates, no values.* Everything above that part 3 needs is now decided: write part 3 (see "Tools" in the main file) before the scan below. At most 5, largest peak first. List Deployments that run 2 or more replicas, have no HPA and no VPA on CPU, and whose busiest-pod peak is above 100m and more than 3 times its p95. Peak and p95 are 15-minute averages here, so that a start-up burst does not count. One query finds the containers and returns their peak in cores:

```text
topk(40, (max by (namespace, container) (max_over_time(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[15m])[14d:15m])) > 0.1) > 3 * max by (namespace, container) (quantile_over_time(0.95, rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[15m])[14d:15m])))
```

If it fails, run it once with `[14d:1h]`; if that fails too, say the scan failed, not "none". If it returns 40 rows, say that the scan may be cut off. For each row find the workload with the owner query of `cpu.md`, and keep it only if that is a Deployment with `kube_deployment_spec_replicas` of 2 or more, no row in `kube_horizontalpodautoscaler_info` and no VPA that controls CPU. If no row is left, say "none". Say that the owner must check that the workload is stateless and that the load varies across all replicas. Give no HPA values: one hot pod or a start-up burst looks the same in these figures.

**Karpenter and spot**

One call joined as in step 1 gives the figures for both:

```text
capacity             = count by (capacity_type, nodepool) (karpenter_nodes_allocatable{cluster_id="CLUSTER",resource_type="cpu"})
workers_below_30_cpu = count(((sum by (node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",node!=""} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="cpu"}) * 0) / on(node) sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="cpu"})) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""}) < 0.3)
pdbs                 = count(count by (namespace, poddisruptionbudget) (kube_poddisruptionbudget_status_current_healthy{cluster_id="CLUSTER"}))
single_replica       = topk(15, max by (namespace, deployment) (kube_deployment_spec_replicas{cluster_id="CLUSTER",namespace!="kube-system"} == 1))
single_replica_count = count(max by (namespace, deployment) (kube_deployment_spec_replicas{cluster_id="CLUSTER",namespace!="kube-system"} == 1))
```

A name without a row counts as 0, except `capacity`: without a `capacity` row the Karpenter metric is missing, so report no spot share and say so in section 8. A `capacity` row without a `nodepool` is not a Karpenter worker pool; leave it out of the spot share.

- For every NodePool: `consolidationPolicy`, `consolidateAfter`, the disruption budget, and the smallest instance size the requirements allow (`karpenter.k8s.aws/instance-cpu`).
- Say when the smallest allowed size is larger than the cluster's total load needs; this is an observation, not a recommendation to use smaller nodes.
- State whether the NodePool settings allow consolidation of under-used nodes (a statement about the settings, not about any node), and give `workers_below_30_cpu`, the worker nodes below 30% requested CPU, as a figure. If step 1 found that nodes are being added or replaced, give the count as a snapshot and do not propose a pool change from it.
- Report the spot share of worker nodes from `capacity`. Control-plane nodes stay on-demand and are not counted.
- For on-demand worker nodes, say whether the NodePool allows spot. If it does, you cannot tell from metrics why Karpenter chose on-demand; say so.
- Before more spot or more consolidation, a workload needs 2 or more replicas and a PodDisruptionBudget. Give `pdbs` and list the Deployments with 1 replica outside `kube-system` from `single_replica`, "15 of N" when `single_replica_count` is higher.

Every finding here that makes nodes fewer, smaller, denser or more often replaced depends on "Fix first" being done; say so next to it.
