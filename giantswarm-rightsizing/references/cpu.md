# CPU: steps 3 to 6

Part of the `giantswarm-rightsizing` skill; `W`, the tool rules and the rule above all others are in its `SKILL.md`. Replace `CLUSTER` with the cluster in scope.

## 3. CPU candidates

A workload is `namespace` + `container`. Use the busiest pod, never the sum over pods: a sum hides one hot replica.

```text
req  = max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu"})
pods = count by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu"} * on(namespace,pod) group_left() (kube_pod_status_phase{cluster_id="CLUSTER",phase="Running"}==1))
p95  = max by (namespace, container) (quantile_over_time(0.95, rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[5m])[14d:15m]))
peak = max by (namespace, container) (max_over_time(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[5m])[14d:15m]))
```

These queries are for ranking only; a wider step is fine there. For the workloads you evaluate, measure the peak again at 5-minute resolution, restricted to them, and use that peak in step 5:

```text
max by (namespace, container) (max_over_time(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[5m])[14d:5m]))
```

If that query fails, give no recommendation for the workloads it covers and say so in section 8.

Rank by `(req - p95) * pods` and work down the ranking. Stop when 15 workloads have a recommendation or 20 have been evaluated, whichever comes first. A workload that a rule in step 5 skips, or that is out of scope, does not count toward the 15; it goes into "Skipped, and why". Say at which rank you stopped.

## 4. Where each request comes from

For every candidate, find out which of these sets the number, because that is what a person has to change:

- **A fixed value in a chart.** No VPA targets the workload, or the VPA's `updateMode` is `Off`, or its container policy for this container has `mode: Off` or `controlledResources` without CPU.
- **A VPA floor.** A VerticalPodAutoscaler in `Initial`, `Auto`, `Recreate` or `InPlaceOrRecreate` mode controls CPU, and the request equals `minAllowed.cpu` or the recommender's own minimum (`uncappedTarget` equal to `target` while usage is far lower). The change is then the floor, not the request.
- **A live VPA recommendation** above the floor: leave it alone.

Read the VPAs once, here, with the paged list of the "VPA" part of `references/autoscaling-and-nodes.md`; step 7 uses the same result. Do not `get` single VPAs. If VPAs were left unread, say for each candidate that an unread VPA may still control it. Read the HelmRelease, the app version and the team from the labels of the owning Deployment, DaemonSet or StatefulSet, in one call, restricted to the candidates' namespaces: `max by (namespace, deployment, label_application_giantswarm_io_team, label_helm_toolkit_fluxcd_io_name, label_app_kubernetes_io_version, label_helm_sh_chart) (kube_deployment_labels{cluster_id="CLUSTER",namespace=~"ns1|ns2"})`, and the same on `kube_daemonset_labels` (`daemonset`) and `kube_statefulset_labels` (`statefulset`), the three joined with `or`. Report the HelmRelease (`helm.toolkit.fluxcd.io/name`), the team (`application.giantswarm.io/team`) and the chart from `helm.sh/chart` where that label is exported; where a label comes back empty, say which one is not set or not exported, not "not determined".

The workload of a container is the owner of its pod. This is the owner query, one call joined as in step 1, restricted to the namespaces and container names you need. Include the names from the OOM list and the above-request list that step 7 will evaluate, so that step 7 does not have to run it again:

```text
pod_owner        = max by (namespace, container, owner_kind, owner_name) (kube_pod_container_info{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"} * on(namespace, pod) group_left(owner_kind, owner_name) max by (namespace, pod, owner_kind, owner_name) (kube_pod_owner{cluster_id="CLUSTER",namespace=~"ns1|ns2",owner_is_controller!="false"}))
replicaset_owner = max by (namespace, replicaset, owner_name) (kube_replicaset_owner{cluster_id="CLUSTER",namespace=~"ns1|ns2",owner_kind="Deployment"})
```

A `pod_owner` row of kind ReplicaSet belongs to the Deployment named in the `replicaset_owner` row whose `replicaset` equals its `owner_name`; without such a row its owner is not a Deployment. Count the owners of a container name after this step, so that two ReplicaSets of one Deployment during a rollout are one owner. If the owner query fails, propose nothing under "Values to set", give no HPA candidates, and say so in section 8.

## 5. Rules for a CPU recommendation

- Reductions only. If the rules below give a value that is not lower than the current request, there is no recommendation.
- Skip a container whose CPU request equals its CPU limit and whose memory request equals its memory limit (Guaranteed QoS, see the rule above all others). Check this per pod with the call below (two expressions, joined as in step 1), restricted to the candidates' namespaces; every `guaranteed` row is a container to skip, and the workload is skipped if any pod matches. If the call fails, or `limits_series` returns no row (the limits metric is missing, so the check proves nothing), make no CPU recommendation at all and say so in section 8.

  ```text
  guaranteed    = max by (namespace, container) ((max by (namespace,pod,container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",namespace=~"ns1|ns2"}) == max by (namespace,pod,container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="cpu",namespace=~"ns1|ns2"})) and (max by (namespace,pod,container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2"}) == max by (namespace,pod,container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2"})))
  limits_series = count(kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"})
  ```
- New CPU request = the larger of (p95 × 1.3) and (peak × 1.0), at least 10m, rounded up to the next 5m.
- If a HorizontalPodAutoscaler scales the workload on CPU utilisation, read its target (T percent) before proposing anything, because utilisation is measured against the request and a smaller request makes it scale out sooner. The new request must then also be at least peak ÷ (T ÷ 100) × 2, so that the busiest pod's peak in `W` stays at or below half the HPA target. Name the HPA, its target and maximum, and the peak as a percentage of the new request. If you cannot read the target, skip the workload.
- Leave CPU limits alone. Where a VPA uses `controlledValues: RequestsAndLimits`, say that the CPU limit will shrink in proportion to the request, and skip the workload if it is throttled above the threshold below.
- Skip a workload when: it is on the OOM list; a container of it restarted in `W` (`kube_pod_container_status_restarts_total` increased; a pod being replaced by a new pod is not a restart); it is throttled in more than 10% of periods on its busiest pod (`max by (namespace, container) (sum by (namespace, pod, container) (increase(container_cpu_cfs_throttled_periods_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d])) / sum by (namespace, pod, container) (increase(container_cpu_cfs_periods_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d])))`, restricted to the candidates); the workload has less than 13 days of history in `W` (26 days when `W` is 28 days); or the total saving is below 100m.
- History is measured per workload, across all its pods, never per pod: pods are young whenever nodes were replaced. Use `count_over_time((max by (namespace, container) (container_cpu_usage_seconds_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}))[14d:1h])`, restricted to the candidates. It returns the hours with data: fewer than 312 of 336 is less than 13 days (fewer than 624 of 672 is less than 26 days for a 28-day window). When you skip a workload for this, give the hours counted.
- Static control-plane pods (kube-apiserver, kube-controller-manager, kube-scheduler, etcd) are out of scope.
- Never recommend removing a workload. List apparently unused ones under "Worth asking the owner".

## 6. What it is worth

Add up the freed CPU. A node goes only when both CPU and memory let it go, so check both with the worker-node figures of step 1. Do this after step 7, which gives the memory figures:
- CPU: `free_cpu_sum` plus the CPU your changes free, in cores (m divided by 1000), is at least `alloc_cpu_min`, the smallest worker node. The freed CPU includes pods on control-plane nodes, so a pass on this side proves little.
- Memory: `free_sum` minus the memory to hold back is at least `alloc_min`. The memory to hold back is, for every container on the OOM list or the above-request list (counted once), the largest of `req_max`, its proposed request if it has one and its working-set peak, minus `req_min`, times its `pods`; never below 0. It counts the working set even where step 7 proposes no raise, because memory in use above a request is not free, whatever it is.

Both are necessary, not sufficient: pools can differ in size, and free room is spread over nodes.

Then state the first case that applies:
1. Step 1 found that nodes are being added or replaced, or returned no `free_sum`, `alloc_min`, `free_cpu_sum` or `alloc_cpu_min` row: claim no saving and say why.
2. Karpenter may not consolidate under-used nodes, or you cannot tell (no NodePool found, the NodePools not read, or pools that differ): the saving from these changes is zero today. Name what holds the node count (from step 1) and what would have to change. Do not recommend that change yourself: it packs pods more densely and belongs to the cluster's owner, after "Fix first".
3. The memory picture is incomplete: the saving is zero today. Say which of these is the reason, and name no resource that holds the nodes:
   - The OOM call or the second call of step 2 failed, or the second call ran only with `[14d:1h]`.
   - A container on the OOM list or the above-request list has no figures of its own from step 7 to compute the hold-back with: it was left out by the cap of 20 or `above_request_count` is above 20, a call of step 7 failed or `limits_series` had no row, it shares its name with other workloads and was not split, or it has no pod now. A container that step 7 measured but gave no value (owner kind, static control-plane pod) still counts with its peak.
   - `no_memory_request_count` is above 0 (no row counts as 0 when the call succeeded): memory used without a request is not in `free_sum`. Give the count and the names as in "Fix first".

   Where system pods run without a memory request this case always applies. That is intended: a saving is only claimed when the memory picture is complete.
4. One check fails: the saving is zero today. Name the resource that holds the nodes (on a cluster full on memory and empty on CPU, freed CPU removes no node).
5. Both checks hold, and the NodePools that hold the worker nodes may consolidate: give the monthly saving for one node, and say that it is an upper bound, because pods must also be allowed to move (PodDisruptionBudgets, taints, pods that cannot be evicted), and that it only comes after "Fix first". This states what the changes are worth; it is not a recommendation to remove a node.

Price assumption until a real price source is wired in: 0.20 USD per hour per `xlarge` node, about 146 USD per month. Always label a saving as based on this assumption.
