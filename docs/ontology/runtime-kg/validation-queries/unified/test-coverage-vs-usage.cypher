// Unified Query 2: Test Coverage vs Production Usage
// ========================================================================
// Use Case: Data-driven test prioritization
//
// Question: "Which controllers manage the most pods but have no E2E tests?"
//
// This query bridges:
// - Architectural layer: Controller test coverage (hasE2ETest relationships)
// - Runtime layer: Actual production pod counts
// - Bridge relationship: Pod -[:MANAGEDBY]-> Controller
//
// Value: Prioritize testing for high-risk, untested controllers

MATCH (controller:Controller)<-[:MANAGEDBY]-(pod:Pod)
WHERE pod.phase = "Running"

WITH controller,
     count(DISTINCT pod) AS managed_pod_count,
     collect(DISTINCT pod.namespace)[0..3] AS sample_namespaces

// Check if controller has E2E test coverage
OPTIONAL MATCH (controller)-[:HAS_E2E_TEST]->(test)

WITH controller,
     managed_pod_count,
     sample_namespaces,
     count(test) AS test_count

WHERE test_count = 0  // No E2E tests
  AND managed_pod_count > 0  // But manages pods

RETURN controller.name AS controller,
       controller.layer AS controller_type,
       controller.file_path AS source_code,
       managed_pod_count AS production_pods_managed,
       sample_namespaces AS affected_namespaces,
       CASE
           WHEN managed_pod_count >= 20 THEN 'CRITICAL - High usage, no tests'
           WHEN managed_pod_count >= 10 THEN 'HIGH - Moderate usage, no tests'
           WHEN managed_pod_count >= 5 THEN 'MEDIUM - Some usage, no tests'
           ELSE 'LOW - Few pods, no tests'
       END AS priority,
       'Write E2E test for ' + controller.name AS recommended_action

ORDER BY managed_pod_count DESC

// Example output:
//   controller: pod-zone
//   controller_type: ZoneController
//   source_code: go-controller/pkg/ovn/controller/zone_pods.go
//   production_pods_managed: 25
//   affected_namespaces: [default, kube-system, openshift-*]
//   priority: CRITICAL - High usage, no tests
//   recommended_action: Write E2E test for pod-zone
//
// Value: If 1 controller manages 25 production pods but has no E2E tests,
//        that's a CRITICAL gap to address first.
