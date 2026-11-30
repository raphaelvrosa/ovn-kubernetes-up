// Unified Query 1: Impact Analysis - Controller Changes → Affected Pods
// ========================================================================
// Use Case: Before deploying a controller change, determine blast radius
//
// Question: "If I change the pod-zone controller, how many live pods are affected?"
//
// This query bridges:
// - Architectural layer: Controller definition (file path, responsibilities)
// - Runtime layer: Live pods in Running state
// - Bridge relationship: Pod -[:MANAGEDBY]-> Controller
//
// Value: Know exact impact BEFORE deploying code changes

// Parameters (set these before running):
// :param controller_name => 'pod-zone'

MATCH (controller:Controller {name: $controller_name})
      <-[:MANAGEDBY]-(pod:Pod)
WHERE pod.phase = "Running"

WITH controller,
     count(DISTINCT pod) AS running_pod_count,
     collect(DISTINCT pod.namespace) AS affected_namespaces,
     collect(DISTINCT pod.name)[0..5] AS sample_pods

OPTIONAL MATCH (controller:Controller)
WHERE controller.name = $controller_name

RETURN controller.name AS controller,
       controller.layer AS controller_type,
       controller.file_path AS source_code_location,
       running_pod_count AS affected_running_pods,
       size(affected_namespaces) AS affected_namespace_count,
       affected_namespaces AS namespaces,
       sample_pods AS sample_pod_names,
       CASE
           WHEN running_pod_count = 0 THEN 'SAFE - No pods affected'
           WHEN running_pod_count < 10 THEN 'LOW RISK - Few pods affected'
           WHEN running_pod_count < 50 THEN 'MEDIUM RISK - Moderate pods affected'
           ELSE 'HIGH RISK - Many pods affected'
       END AS risk_assessment

// Example usage:
//   :param controller_name => 'pod-zone'
//
// Expected output:
//   controller: pod-zone
//   controller_type: ZoneController
//   source_code_location: go-controller/pkg/ovn/controller/zone_pods.go
//   affected_running_pods: 5
//   affected_namespace_count: 3
//   namespaces: [default, kube-system, local-path-storage]
//   sample_pod_names: [test-pod-worker1, coredns-...]
//   risk_assessment: LOW RISK - Few pods affected
