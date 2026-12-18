---
name: giantswarm-observability
description: Use when a question about a Giant Swarm installation touches metrics, logs, dashboards or alerts — to query the installation's metrics, to find its Grafana, to hand the person a Grafana link that opens a query in Explore, or to say where logs and alerts live. Carries the observability stack (Mimir for metrics, Loki for logs, Grafana in front of both on every management cluster), the Grafana URL scheme, where the portal links to it, and the Explore link recipe with its data source names and `orgId=1`.
metadata:
  version: "1.0.0"
---

# Observability on a Giant Swarm installation

Every management cluster runs the same stack for its installation: **Mimir** stores the metrics,
**Loki** the logs, and **Grafana** shows both, holds the dashboards and manages the alerts. Some
installations also offer traces in Grafana. How to read a series or a log once you have it is the
`monitoring-analysis` skill; the terms installation and organization are the
`giantswarm-cluster-management` skill.

## Querying

- Metrics come through Muster's `x_prometheus_*` tools, which query the installation's Mimir:
  `filter_tools {"pattern": "x_prometheus_*"}`, then `describe_tool` before the first call. Its schema
  names the `management_cluster` values it accepts; take them from the `enum`, never guess them.
- Series carry the workload cluster's name in the `cluster_id` label, so a query about one cluster
  filters on it: `up{cluster_id="orchard"}`. Look the labels up (the tools' label and series reads) before
  you rely on any other.
- Logs: where `filter_tools {"query": "loki logs"}` finds no tool, the agent has no log access; read
  the pod's logs through `x_kubernetes_*` for what is still running, and give the person an Explore link to
  Loki for the rest.

## Grafana

- The address is `https://grafana.<installation base domain>`, where the **installation base domain**
  is the management cluster's own domain and already begins with the installation's name: installation
  `meadow` with installation base domain `meadow.example.io` has its Grafana at
  `https://grafana.meadow.example.io`. Never put the installation's name in front of it a second time.
- Read the installation base domain from the management cluster: the host of its Grafana `Ingress`
  (through `x_kubernetes_*`) is the Grafana address itself, `grafana.` followed by the installation base
  domain. In the portal, the environment's page `/platform/environments/<installation>` shows the same
  address as its Grafana link; point the person there when you cannot read the `Ingress`. Never make a
  domain up; where neither works, ask.
- A cluster's page in the portal links to that cluster's overview dashboard and to its alerts in
  Grafana.
- A link always carries `orgId=1`: the Grafana organization that the installation's customers and Giant
  Swarm staff can both open. Without it, Grafana may open an organization the person cannot see.

## A link that opens a query

Grafana's Explore page takes the query in its URL. Build it so the person sees the same series or log
lines you saw, on the address from above:

```
https://grafana.<installation base domain>/explore?schemaVersion=1&orgId=1&panes=<panes, URL-encoded>
```

e.g. `https://grafana.meadow.example.io/explore?schemaVersion=1&orgId=1&panes=…`. The data source appears
twice in `panes`, on the pane and on the query; both must name the same one. Take the whole template for
the data source, never edit one into the other.

Metrics (Mimir, `gs-mimir`, `expr` a PromQL query):

```json
{"row":{"datasource":"gs-mimir","queries":[{"refId":"A","expr":"up{cluster_id=\"orchard\"}","range":true,"datasource":{"type":"prometheus","uid":"gs-mimir"},"editorMode":"code"}],"range":{"from":"now-1h","to":"now"},"compact":false}}
```

Logs (Loki, `gs-loki`, `expr` a LogQL query; Loki takes `queryType`, not Prometheus's `range: true`):

```json
{"row":{"datasource":"gs-loki","queries":[{"refId":"A","expr":"{cluster_id=\"orchard\", namespace=\"kube-system\"}","queryType":"range","datasource":{"type":"loki","uid":"gs-loki"},"editorMode":"code"}],"range":{"from":"now-1h","to":"now"},"compact":false}}
```

- The pane's `range` is the window you looked at: `now-1h` to `now`, or the event's window in epoch milliseconds.
- Encode `panes` as a URL component, e.g. in the runtime's `bash`:
  `python3 -c 'import sys,urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' '<panes JSON>'`.
- Give the link as a link with a name ("the query in Grafana"), not as a raw URL. You cannot open it
  yourself; say so if the person asks whether it works.
