# Autoscaling and nodes: step 7

Part of the `giantswarm-rightsizing` skill; `W`, the tool rules and the rule above all others are in its `SKILL.md`. Replace `CLUSTER` with the cluster in scope.

These are findings for the owner of the cluster; only "Values to set" proposes memory values and HPA candidates. Report each finding with its number, and never recommend a change that lowers memory.

**VPA**
- Count the VPAs from the list. The list shows no update mode, so give the mode for the VPAs you read with `get`, and say how many you did not read and that one of them may still control a workload.
- For each VPA that targets a CPU candidate from step 3: is the CPU request held up by `minAllowed.cpu` or by the recommender's minimum? Report the floor, the usage, how many pods it applies to, and the floor the data supports (the step 5 value).
- Memory floors are reported as they are and never recommended down.

**HPA**
- List the HPAs with minimum, maximum and the range of replicas actually used in `W`:
  `kube_horizontalpodautoscaler_spec_min_replicas`, `kube_horizontalpodautoscaler_spec_max_replicas`, and `max_over_time` / `min_over_time` of `kube_horizontalpodautoscaler_status_current_replicas` over `W`.
- Flag an HPA that never left its minimum in `W` and has a minimum above 2: the minimum may be too high. Never recommend a minimum below 2.
- Flag a workload where an HPA scales on CPU and a VPA also controls CPU: the two work against each other. Do not suggest removing a VPA that controls memory.

**Values to set**

Where the data supports it, give the memory value to set. A person applies these; you never do. Extra queries allowed here: the two memory peaks, the requests and limits call below, and the owner query of `cpu.md`. Propose nothing for a namespace and container name with more than one owner, or with an owner other than a Deployment, StatefulSet or DaemonSet, or with no pod now; for those, report the OOM kill or the peak and the owner kind ("owner unknown" when there is no pod), and give no value. If no workload meets a rule, say "none"; never stretch a rule.

Requests and limits, one call joined as in step 1, in Mi, restricted to the workloads you evaluate:

```text
req_min = min by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
req_max = max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
lim_max = max by (namespace, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
```

*Memory values, raise only.* For the workloads on the OOM list and the above-request list (at most 15, a workload on both lists counted once: the OOM list first, then the above-request list by largest overage), except static control-plane pods, which stay in "Fix first" without a value. Name every workload you did not evaluate because of the cap.
- Peak of the busiest pod over `W`: `max by (namespace, container) (max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d]))`. If it fails, propose nothing here and say so in section 8.
- Cache check: run the same query on `container_memory_rss` (RSS peak). Working set counts active file cache, which grows with the limit and which the kernel frees before an OOM kill. For a container that was not OOM-killed in `W` and whose RSS peak is below half its working-set peak, use the RSS peak as the peak below, show both peaks, and say that the rest is file cache or mapped files and that the owner must rule out a memory-backed volume (`emptyDir` with `medium: Memory`), which is never freed. If the RSS query fails or has no row for it, use the working-set peak. If nothing then changes, propose nothing and say so.
- Proposed memory request = the larger of the current request and the peak, in Mi (bytes ÷ 1048576). If the peak is the larger, round it up to a multiple of 10Mi when it is below 100Mi, otherwise of 50Mi; a current value is kept as it is. Never a value below the current request. "Current request" is the largest over pods. If the peak is above the smallest request but not above the largest, propose no request and say that pods of this container run with different requests, with both values; the limit rule below still applies. If the container has no memory request, propose nothing and say so.
- Only a container that has a memory limit gets a limit proposal (no row in the limits query means no limit; never propose a first one). If it was OOM-killed, or the proposed request is above 80% of the limit, propose a limit: the larger of the current limit and the headroom value, the latter rounded up like the request by its own size. The headroom value is twice the peak for a peak up to 1024Mi; above that it is the larger of peak + 1024Mi and peak × 1.3. If an OOM-killed container's limit is already at least the headroom value, propose no limit and say that the data in `W` does not explain the kill. Never a value below the current limit. If request and limit are equal now, propose that limit as the request too, so that the QoS class stays. Say once under the table that a sampled peak can be below the usage at the kill, and that the OOM flag stays set while the pod lives, so the kill can be older than `W`.
- If a VPA with a mode other than `Off` and memory in `controlledResources` controls it, the change is that VPA's `minAllowed.memory`, raised to the proposed request, and its `maxAllowed.memory` if that is lower.
- Read the smallest worker node's allocatable memory once: `min(karpenter_nodes_allocatable{cluster_id="CLUSTER",resource_type="memory"})` ÷ 1048576. Say under the table when a proposed limit is above it. A proposed request above it does not fit on that node: say so, and for a DaemonSet propose nothing.
- Do not propose or suggest a new VPA for memory: it acts on every container of a pod and can lower the memory of one it does not name.
- Add up the memory these raises request in total and compare it with the memory not yet requested on the nodes; say where a pod (for a DaemonSet: on the fullest node) may not fit. It goes into section 4.

*No new VPA for CPU.* Do not propose or suggest one: the CPU table value already covers the busiest pod's peak. A change to an existing VPA's CPU floor stays in the CPU table.

*HPA candidates, no values.* At most 5, largest peak first. List Deployments that run 2 or more replicas, have no HPA and no VPA on CPU, and whose busiest-pod peak is above 100m and more than 3 times its p95. Peak and p95 are 15-minute averages here, so that a start-up burst does not count. One query finds the containers and returns their peak in cores:

```text
topk(40, (max by (namespace, container) (max_over_time(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[15m])[14d:15m])) > 0.1) > 3 * max by (namespace, container) (quantile_over_time(0.95, rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[15m])[14d:15m])))
```

If it fails, run it once with `[14d:1h]`; if that fails too, say the scan failed, not "none". If it returns 40 rows, say that the scan may be cut off. For each row find the workload with the owner query of `cpu.md`, and keep it only if that is a Deployment with `kube_deployment_spec_replicas` of 2 or more, no row in `kube_horizontalpodautoscaler_info` and no VPA that controls CPU. If no row is left, say "none". Say that the owner must check that the workload is stateless and that the load varies across all replicas. Give no HPA values: one hot pod or a start-up burst looks the same in these figures.

**Karpenter**
- For every NodePool: `consolidationPolicy`, `consolidateAfter`, the disruption budget, and the smallest instance size the requirements allow (`karpenter.k8s.aws/instance-cpu`).
- Say when the smallest allowed size is larger than the cluster's total load needs; this is an observation, not a recommendation to use smaller nodes.
- State whether under-used nodes can be removed at all, and count the worker nodes below 30% requested CPU. If step 1 found that nodes are being added or replaced, give the count as a snapshot and do not propose a pool change from it.

**Spot**
- Nodes by capacity type and pool: `count by (capacity_type, nodepool) (karpenter_nodes_allocatable{cluster_id="CLUSTER",resource_type="cpu"})`. Report the spot share of worker nodes. Control-plane nodes stay on-demand and are not counted.
- For on-demand worker nodes, say whether the NodePool allows spot. If it does, you cannot tell from metrics why Karpenter chose on-demand; say so.
- Before more spot or more consolidation, a workload needs 2 or more replicas and a PodDisruptionBudget. Count PodDisruptionBudgets (`kube_poddisruptionbudget_status_current_healthy`) and list Deployments with 1 replica outside `kube-system`.

Every finding here that makes nodes fewer, smaller, denser or more often replaced depends on "Fix first" being done; say so next to it.
