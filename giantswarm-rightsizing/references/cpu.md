# CPU: steps 3 to 6

Part of the `giantswarm-rightsizing` skill; `W`, the tool rules and the rule above all others are in its `SKILL.md`. Replace `CLUSTER` with the cluster in scope.

## 3. CPU candidates

A workload is `namespace` + `container`. Use the busiest pod, never the sum over pods: a sum hides one hot replica.

The ranking is one query, so that its result stays small on any cluster. It returns the 30 workloads with the largest `(req - p95) * pods`, in cores, and only those whose request is above their p95:

```text
topk(30, ((max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",node!=""}) - on(namespace, container) max by (namespace, container) (quantile_over_time(0.95, rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",container!=""}[5m])[14d:15m]))) * on(namespace, container) count by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",node!=""} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1))) > 0)
```

If it fails or its result is cut, run it once more as `topk(20, ...)` with `[14d:1h]` in place of `[14d:15m]` and say in section 8 that the ranking used hourly samples. If that fails too, make no CPU recommendation and say so.

Sort the rows by value, largest first: that is the ranking. Then read the figures for ranks 1 to 20, restricted to their namespaces and container names, and use only the rows of those pairs. `req` and `pods` in one call joined as in step 1, `p95` and `peak` as one call each. `pods` counts the running and starting pods that are on a node; `peak` is measured at 5-minute resolution and is the peak that step 5 uses:

```text
req  = max by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",node!="",namespace=~"ns1|ns2",container=~"c1|c2"})
pods = count by (namespace, container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",node!="",namespace=~"ns1|ns2",container=~"c1|c2"} * on(namespace,pod) group_left() max by (namespace,pod) (kube_pod_status_phase{cluster_id="CLUSTER",phase=~"Running|Pending"}==1))
p95  = max by (namespace, container) (quantile_over_time(0.95, rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[5m])[14d:15m]))
peak = max by (namespace, container) (max_over_time(rate(container_cpu_usage_seconds_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[5m])[14d:5m]))
```

If one of these fails, give no recommendation for the workloads it covers and say so in section 8; the `p95` call has the one rerun named in the main file.

Work down the ranking. Stop when 15 workloads have a recommendation or 20 have been evaluated, whichever comes first. A workload that a rule in step 5 skips, or that is out of scope, does not count toward the 15; it goes into "Skipped, and why". Say at which rank you stopped.

## 4. Where each request comes from

For every candidate, find out which of these sets the number, because that is what a person has to change:

- **A fixed value in a chart.** No VPA targets the workload, or the VPA's `updateMode` is `Off`, or its container policy for this container has `mode: Off` or `controlledResources` without CPU.
- **A VPA floor.** A VerticalPodAutoscaler in `Initial`, `Auto`, `Recreate` or `InPlaceOrRecreate` mode controls CPU, and the request equals `minAllowed.cpu` or the recommender's own minimum (`uncappedTarget` equal to `target` while usage is far lower). The change is then the floor, not the request.
  - A workload held by a floor still goes through every rule of step 5, skips included, and is a row of the table only if it gets a recommendation; being held by a floor is not a reason to drop it. The proposed value is the one the data supports for this workload, and the column "where the request comes from" names the floor and its value; for a row held by the recommender minimum it is what the workload would need, not a change to its own chart. A change to a floor in the CPU table changes the CPU part only and never lowers `minAllowed.memory`; the memory raises of step 7 are the only memory change.
  - For the recommender's own minimum, only when a VPA that controls CPU targets a candidate whose request is not `minAllowed.cpu`:
    - Add two expressions, each with its own `q`, to the label call below: `label_replace(max by (namespace, deployment) (kube_deployment_spec_replicas{cluster_id="CLUSTER",deployment=~".*recommender.*"}), "q", "recommender", "", "")` and `label_replace(max by (namespace, container) (kube_pod_container_info{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"} * on(namespace, pod) group_left() count by (namespace, pod) (kube_pod_container_info{cluster_id="CLUSTER",namespace=~"ns1|ns2"})), "q", "pod_containers", "", "")`.
    - `get` the Deployment the `recommender` row names, once. If several rows come back, `get` only the one whose name contains `vertical-pod-autoscaler` or `vpa`; if that leaves none or more than one, `get` none and treat it as not read.
    - The minimum is the value of `--pod-recommendation-min-cpu-millicores` in its container `args` or `command`, 25 when the flag is not set. A container's minimum is that value divided by the number of containers in its pod, which the `pod_containers` row gives (the highest count if pods of one container name differ).
    - Compare the request in m (cores times 1000) with that share to within 1m; if the `pod_containers` row is missing, compare it with the value and with half, a third and a quarter of it. If nothing matches, the recommender minimum does not hold it: write "held at X by a floor not identified" and do not name the flag.
    - Say once under the table what the current minimum is (the value you read, or 25 when the flag is not set), which rows it holds, and that it is a setting of the recommender: it applies to every VPA that recommender serves, including workloads this report did not evaluate or skipped (throttled, OOM-killed or Guaranteed ones). So give no new or target value for the flag, and no freed CPU for changing it other than part (b) of step 6, which counts only the rows of this report. The rows show what these workloads would need, and whoever runs the VPA decides.
    - If no `recommender` row comes back or the `get` fails, keep the rows, write "recommender minimum, not read", and say so in section 8. Its memory flag is never part of a recommendation.
- **A live VPA recommendation** above the floor: leave it alone. Such a workload is not a row of the table and is in neither part of step 6.

Read the VPAs once, here, with the paged list of the "VPA" part of `references/autoscaling-and-nodes.md`; step 7 uses the same result. Do not `get` single VPAs. If VPAs were left unread, say for each candidate that an unread VPA may still control it. Read the HelmRelease, the app version and the team from the labels of the owning Deployment, DaemonSet or StatefulSet, in one call, restricted to the candidates' namespaces: `max by (namespace, deployment, label_application_giantswarm_io_team, label_helm_toolkit_fluxcd_io_name, label_app_kubernetes_io_version, label_helm_sh_chart) (kube_deployment_labels{cluster_id="CLUSTER",namespace=~"ns1|ns2"})`, and the same on `kube_daemonset_labels` (`daemonset`) and `kube_statefulset_labels` (`statefulset`), the three joined with `or`; this is the label call, and the rows of the `recommender` and `pod_containers` expressions come back in it with their `q` label. Report the HelmRelease (`helm.toolkit.fluxcd.io/name`), the team (`application.giantswarm.io/team`) and the chart from `helm.sh/chart` where that label is exported; where a label comes back empty, say which one is not set or not exported, not "not determined".

The workload of a container is the owner of its pod. This is the owner query, one call joined as in step 1, restricted to the namespaces and container names you need. Include the names from the OOM list and the above-request list that step 7 will evaluate, so that step 7 does not have to run it again:

```text
pod_owner        = max by (namespace, container, owner_kind, owner_name) (kube_pod_container_info{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"} * on(namespace, pod) group_left(owner_kind, owner_name) max by (namespace, pod, owner_kind, owner_name) (kube_pod_owner{cluster_id="CLUSTER",namespace=~"ns1|ns2",owner_is_controller!="false"}))
replicaset_owner = max by (namespace, replicaset, owner_name) (kube_replicaset_owner{cluster_id="CLUSTER",namespace=~"ns1|ns2",owner_kind="Deployment"} * on(namespace, replicaset) group_left() max by (namespace, replicaset) (label_replace(kube_pod_owner{cluster_id="CLUSTER",namespace=~"ns1|ns2",owner_kind="ReplicaSet",owner_is_controller!="false"} and on(namespace, pod) kube_pod_container_info{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}, "replicaset", "$1", "owner_name", "(.+)")))
```

`replicaset_owner` covers only ReplicaSets that own a pod with one of the named containers, so that old revisions and other workloads do not fill the result. A `pod_owner` row of kind ReplicaSet belongs to the Deployment named in the `replicaset_owner` row whose `replicaset` equals its `owner_name`; without such a row its owner is not a Deployment. Count the owners of a container name after this step, so that two ReplicaSets of one Deployment during a rollout are one owner. If the owner query fails, propose nothing under "Values to set", give no HPA candidates, and say so in section 8.

## 5. Rules for a CPU recommendation

- Reductions only. If the rules below give a value that is not lower than the current request, there is no recommendation.
- Skip a container whose CPU request equals its CPU limit and whose memory request equals its memory limit (Guaranteed QoS, see the rule above all others). Check this per pod with the call below (two expressions, joined as in step 1), restricted to the candidates' namespaces; every `guaranteed` row is a container to skip, and the workload is skipped if any pod matches. If the call fails, or `limits_series` returns no row (the limits metric is missing, so the check proves nothing), make no CPU recommendation at all and say so in section 8.

  ```text
  guaranteed    = max by (namespace, container) ((max by (namespace,pod,container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="cpu",namespace=~"ns1|ns2"}) == max by (namespace,pod,container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="cpu",namespace=~"ns1|ns2"})) and (max by (namespace,pod,container) (kube_pod_container_resource_requests{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2"}) == max by (namespace,pod,container) (kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory",namespace=~"ns1|ns2"})))
  limits_series = count(kube_pod_container_resource_limits{cluster_id="CLUSTER",resource="memory"})
  ```
- New CPU request = the larger of (p95 × 1.3) and (peak × 1.0), at least 10m, rounded up to the next 5m.
- Find the HPAs of the candidates as a call of step 5, so that the CPU table is not written before they are known: `max by (namespace, horizontalpodautoscaler, scaletargetref_kind, scaletargetref_name) (kube_horizontalpodautoscaler_info{cluster_id="CLUSTER",namespace=~"ns1|ns2"})`, restricted to the candidates' namespaces. If it fails, skip every candidate and say so in section 8. For a candidate that a row targets, `get` that HPA to read its metrics and targets. If a HorizontalPodAutoscaler scales the workload on CPU utilisation, read its target (T percent) before proposing anything, because utilisation is measured against the request and a smaller request makes it scale out sooner. The new request must then also be at least peak ÷ (T ÷ 100) × 2, so that the busiest pod's peak in `W` stays at or below half the HPA target. Name the HPA, its target and maximum, and the peak as a percentage of the new request. If you cannot read the target, skip the workload.
- Leave CPU limits alone. Where a VPA uses `controlledValues: RequestsAndLimits`, say that the CPU limit will shrink in proportion to the request, and skip the workload if it is throttled above the threshold below.
- Skip a workload when: it is on the OOM list (if the OOM call failed or was cut, that is every workload); a container of it restarted in `W` (`kube_pod_container_status_restarts_total` increased; a pod being replaced by a new pod is not a restart); it is throttled in more than 10% of periods on its busiest pod (`max by (namespace, container) (sum by (namespace, pod, container) (increase(container_cpu_cfs_throttled_periods_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d])) / sum by (namespace, pod, container) (increase(container_cpu_cfs_periods_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}[14d])))`, restricted to the candidates); the workload has less than 13 days of history in `W` (26 days when `W` is 28 days); or the freed CPU of the workload (request now minus proposed, times `pods`) is below 100m.
- History is measured per workload, across all its pods, never per pod: pods are young whenever nodes were replaced. Use `count_over_time((max by (namespace, container) (container_cpu_usage_seconds_total{cluster_id="CLUSTER",namespace=~"ns1|ns2",container=~"c1|c2"}))[14d:1h])`, restricted to the candidates. It returns the hours with data: fewer than 312 of 336 is less than 13 days (fewer than 624 of 672 is less than 26 days for a 28-day window). When you skip a workload for this, give the hours counted.
- Static control-plane pods (kube-apiserver, kube-controller-manager, kube-scheduler, etcd) are out of scope.
- Never recommend removing a workload. List apparently unused ones under "Worth asking the owner".

When the results of all step 5 calls are in, report section 3 is decided: write part 2 (see "Tools" in the main file).

## 6. What it is worth

Do this after step 7, which gives the memory raises; it is section 4, written in part 4. State figures only, with no amount of money and no number of nodes that could go:
- The freed CPU, in cores (m divided by 1000), in two parts. (a): the sum, over the rows of the CPU table whose request is a fixed value in a chart and whose VPAs were read whole, of the request now minus the proposed one, times the `pods` of step 3. (b): the same sum over every other row: rows held by a floor (`minAllowed.cpu` of a VPA, or the recommender minimum, also when it is "not read"), rows "held by a floor not identified", and rows for which VPAs were left unread; label it "only after the floor is changed by its owner, or the VPA question is settled". A row is in exactly one part. Never state part (b), or any other figure, as what a value of the recommender's flag frees.
- The memory the raises of step 7 add, in Mi (its total of increases times `pods`).
- The room on the worker nodes after both: `free_cpu_sum` plus part (a) of the freed CPU (part (b) is given separately and not added), and `free_sum` minus the added memory. Say that both are counted from requests, so memory in use without a request or above one is not in them, and that the freed CPU includes pods on control-plane nodes. If step 1 returned no `free_sum` or `free_cpu_sum` row, give the room that has no row as "not available" and put it in section 8; do not count a missing row as 0 here. If step 1 found that nodes are being added or replaced, label the room as a snapshot. If step 7 could not evaluate every container on the OOM list and the above-request list, say that the memory room is an upper bound. If the memory room is below 0, say that by this count the raises need more room than the worker nodes have, that the count includes pods on control-plane nodes and so errs low, that the raises stay as proposed, and that the node count may rise.
- What holds the node count, from step 1: the NodePool settings, the nodes above 90% requested memory, and whether nodes are being added or replaced. If the NodePools could not be read, say that and put it in section 8.

Never say that these changes save an amount, or that a node can be removed. Whether a node goes depends on memory in use, on where the free room is, and on whether pods may move (PodDisruptionBudgets, taints, pods that cannot be evicted), and an amount needs a price source that this skill does not have. Say once that the report gives no saving in money for that reason. Do not recommend a change to the NodePool settings yourself: it packs pods more densely and belongs to the cluster's owner, after "Fix first".
