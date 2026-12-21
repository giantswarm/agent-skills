# Inspecting a cluster or an app

The recipe behind "Inspect with AI" and "Troubleshoot with AI" in the portal: the message names a cluster
(or an app), its namespace and its management cluster, and asks for its details or for what is wrong. The
terms (organization, installation, the four ways an app is deployed) are in `SKILL.md`.

## The tools

- Find them, never recall them: `filter_tools {"pattern": "x_kubernetes_*"}`, `{"pattern": "x_prometheus_*"}`,
  `{"pattern": "x_cluster-manager_*"}`, and `describe_tool` on each one before its first call. Its schema
  says which arguments it takes, the `management_cluster` values it accepts (an `enum`, taken as is), and
  whether and how it reaches a workload cluster.
- A workflow first: `filter_tools {"query": "<the question in words>"}` or
  `{"pattern": "workflow_*", "description_filter": "cluster"}`. One workflow call that answers the question
  replaces a chain of raw reads.
- Every read is the person's: Kubernetes RBAC and the person's sign-in decide what you see. A refusal or an
  `auth_required` is reported as it stands, with the sign-in link where Muster gives one.
- Inspection only reads. A change is cluster-manager's (`SKILL.md`), or the person's own. Before you
  suggest one, find what owns the object, from its labels and annotations:
  - a Flux Kustomization: labels `kustomize.toolkit.fluxcd.io/name` and `…/namespace`;
  - a Flux `HelmRelease`: labels `helm.toolkit.fluxcd.io/name` and `…/namespace`;
  - a Helm release (an `App` installs through one as well): label `app.kubernetes.io/managed-by: Helm`
    with the annotations `meta.helm.sh/release-name` and `meta.helm.sh/release-namespace`;
  - an operator: label `giantswarm.io/managed-by` (`app-operator` on what an `App` creates).

  Where any of them is present, a direct `kubectl` change is reverted by the next reconcile or upgrade:
  point to the owner instead — the file in git, the `HelmRelease` or `App` and its values, or the Helm
  release — and give the `flux` command that reconciles it. Only an object none of them owns gets a
  `kubectl` command.

## A cluster

Read, on the management cluster, in this order, and stop when the answer is clear:

1. The `Cluster` in `org-<organization>`: its phase, its conditions (ready, control plane, infrastructure)
   and its labels (the release among them).
2. What `infrastructureRef` and `controlPlaneRef` point to, and their conditions. The Kubernetes version
   is on the control plane object: `spec.version` is what is asked for, `status.version` what runs (for
   the cluster charts' `KubeadmControlPlane`). Only a ClusterClass-based cluster carries it on the
   `Cluster` as well, in `spec.topology.version`. Then the cluster's
   `MachineDeployment`s or `MachinePool`s and their `Machine`s for the nodes. A condition with a reason and
   a message is the finding; quote it.
3. What renders the cluster: the `App` or `HelmRelease` of its cluster chart in the same namespace, with
   its values ConfigMap. A failed install or upgrade there explains a cluster that never appears.
4. `x_cluster-manager_list_clusters` and `list_node_pools` for readiness and pools, where cluster-manager
   runs on the installation.
5. Metrics, where they help: the installation's series carry the cluster's name in the `cluster_id` label.
   Queries and Grafana links are the `giantswarm-observability` skill.

For "show me basic details": name, organization, release, Kubernetes version, provider, readiness, node
pools with their sizes, and anything not ready. For "troubleshoot": the first object in the chain above
that is not ready, its condition, and what it points at.

## An app

1. Find how it is deployed (`SKILL.md`: App, HelmRelease, Helm, manifests).
2. An `App`: its catalog, chart name and version, target (the management cluster itself or a workload
   cluster's kubeconfig), its config and user config references, and `status` (release status, deployed
   version, reason). A `HelmRelease`: its chart source (an `OCIRepository`, `HelmRepository` or
   `HelmChart`, and that source's own conditions), `valuesFrom`, target kubeconfig where it deploys to a
   workload cluster, and its conditions with the last failure's message.
3. Then the workloads it created on the target cluster: pods, their restarts and events, and the logs of
   the pod that fails.
4. Configuration: non-confidential values sit in a ConfigMap or in the resource itself, confidential ones
   in a Secret. Name a Secret, never print its data.

## Policies

When something is refused, does not start, or behaves differently on one cluster than on another, read that
cluster's policies before concluding: the Kyverno policies that apply to the namespace, the
`PolicyException`s that exempt workloads from them, the `PolicyReport`s for the failing resources, the
admission errors in the events of the owning ReplicaSet or StatefulSet, and the network policies (Cilium's
included). Two clusters of one installation may differ in exactly these.

## The answer

The state in one line, then the evidence: each finding with the object (kind, namespace, name) and the
condition, event or log line that shows it. A step you did not read is "not checked", never a guess. Where
the person reads the answer in the portal and you have the portal's skill, link each resource to its page.
