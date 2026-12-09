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

Where the data supports it, give the memory value to set. A person applies these; you never do. Extra queries allowed here: the two memory peaks, the requests and limits call below, the owner query of `cpu.md`, the per-owner call and the free-memory call. Run the owner query first. A namespace and container name with more than one owner is split with the per-owner call below; propose nothing for an owner other than a Deployment, StatefulSet or DaemonSet, or for a name with no pod now; for those, report the OOM kill or the peak and the owner kind ("owner unknown" when there is no pod), and give no value. If no workload meets a rule, say "none"; never stretch a rule.

Requests and limits, one call joined as in step 1, in Mi, restricted to the workloads you evaluate:

```text
req_min = min by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
req_max = max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
lim_max = max by (namespace, container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2",container=~"c1|c2"}) / 1048576
```

Per-owner call, for a container name that several workloads share (at most 3 names, largest overage first; name the rest as not split). One call joined as in step 1, with `q` set to the owner's name and the figure, for example `alloy-logs peak`. For each owner, with `OWNER` the workload name from the owner query:

```text
peak    = max(max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*"}[14d])) / 1048576
rss     = max(max_over_time(container_memory_rss{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*"}[14d])) / 1048576
req_min = min(kube_pod_container_resource_requests{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"}) / 1048576
req_max = max(kube_pod_container_resource_requests{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"}) / 1048576
lim_max = max(kube_pod_container_resource_limits{cluster_id="CLUSTER",namespace="NS",container="NAME",pod=~"OWNER-.*",resource="memory"}) / 1048576
```

The pod name pattern assumes pods are named after their workload. If one owner's name is the start of another's (`app` and `app-worker`), the figures mix: propose nothing for that container name and say so. Otherwise treat each owner as its own row from here on; an owner whose peak is not above its `req_min` leaves the above-request list, and say that the list entry came from a shared container name.

*Memory values, raise only.* For the workloads on the OOM list and the above-request list (at most 15, a workload on both lists counted once: the OOM list first, then the above-request list by largest overage), except static control-plane pods, which stay in "Fix first" without a value. Name every workload you did not evaluate because of the cap.
- Peak of the busiest pod over `W`: `max by (namespace, container) (max_over_time(container_memory_working_set_bytes{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d]))`. If it fails, propose nothing here and say so in section 8.
- Cache check: run the same query on `container_memory_rss` (RSS peak). Working set counts active file cache, which grows with the limit and which the kernel frees before an OOM kill; RSS does not. For a container that was not OOM-killed in `W` and whose RSS peak is not above its current request, propose no request: show both peaks, say that the part above the request is file cache, mapped files or shared memory, that the owner must rule out a memory-backed volume (`emptyDir` with `medium: Memory`) and shared memory such as a database buffer, neither of which is freed, and that the kubelet still counts it when it picks pods to evict from a node under memory pressure. In every other case (OOM-killed, or RSS peak above the request) the peak below is the working-set peak. If the RSS query fails or has no row for the container, use the working-set peak. This rule has no ratio in it on purpose: a container moves between "nothing" and a raise only when its RSS crosses its own request.
- Proposed memory request = the larger of the current request and the peak, in Mi (bytes ÷ 1048576). If the peak is the larger, round it up to a multiple of 10Mi when it is below 100Mi, otherwise of 50Mi; a current value is kept as it is. Never a value below the current request. "Current request" is the largest over pods. If the peak is above the smallest request but not above the largest, propose no request and say that pods of this container run with different requests, with both values; the limit rule below still applies. If the container has no memory request, propose nothing and say so.
- Only a container that has a memory limit gets a limit proposal (no row in the limits query means no limit; never propose a first one). If it was OOM-killed, or the proposed request is above 80% of the limit, propose a limit: the larger of the current limit and the headroom value, the latter rounded up like the request by its own size. The headroom value is twice the peak for a peak up to 1024Mi; above that it is the larger of peak + 1024Mi and peak × 1.3. If an OOM-killed container's limit is already at least the headroom value, propose no limit and say that the data in `W` does not explain the kill. Never a value below the current limit. If request and limit are equal now, propose that limit as the request too, so that the QoS class stays. Say once under the table that a sampled peak can be below the usage at the kill, and that the OOM flag stays set while the pod lives, so the kill can be older than `W`.
- If a VPA with a mode other than `Off` and memory in `controlledResources` controls it, the change is that VPA's `minAllowed.memory`, raised to the proposed request, and its `maxAllowed.memory` if that is lower.
- Fit check, one call joined as in step 1: the memory not yet requested on the fullest and on the emptiest worker node, in Mi, and the smallest worker node's allocatable memory.

  ```text
  free_min  = min((sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) - (sum by (node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",node!=""} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * 0)) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  free_max  = max((sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) - (sum by (node) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",node!=""} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1)) or sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * 0)) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  alloc_min = min(sum by (node) (kube_node_status_allocatable{cluster_id="CLUSTER",resource="memory"}) * on(node) group_left() max by (node) (kube_node_labels{cluster_id="CLUSTER",label_giantswarm_io_machine_pool!=""})) / 1048576
  ```

  The increase is the proposed request minus the current one, per pod. A DaemonSet raise fits only if the increase is at most `free_min`; any other raise fits if the increase is at most `free_max`. Mark a raise that does not fit as "needs a node first" in the "fix first" column and say that the pod would stay pending until a node is added or other pods move. Keep the value: the raise is still right, only its order changes. A proposed request above `alloc_min` fits on no node of that size: say so, and for a DaemonSet propose nothing. Say under the table when a proposed limit is above `alloc_min`. If step 1 found that nodes are being added or replaced, say that the fit figures are a snapshot.
- Do not propose or suggest a new VPA for memory: it acts on every container of a pod and can lower the memory of one it does not name.
- Add up the memory these raises request in total, with the number of raises marked "needs a node first". It goes into section 4.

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
