// Unified Query 5: Controller Resource Summary
// ========================================================================
// Use Case: Operational dashboard - what each controller manages
//
// Question: "What runtime resources does each controller manage/generate?"
//
// This query bridges:
// - Architectural layer: All defined controllers
// - Runtime layer: Pods, ACLs, NATs they manage/generate
// - Bridge relationships: managedBy, generatedBy
//
// Value: Operational visibility - know what each controller is responsible for

// Get all controllers from architectural layer
MATCH (controller:Controller)

// Count managed pods
OPTIONAL MATCH (controller)<-[:MANAGEDBY]-(pod:Pod)
WHERE pod.phase = "Running"
WITH controller,
     count(DISTINCT pod) AS managed_pods,
     collect(DISTINCT pod.namespace)[0..3] AS pod_namespaces

// Count generated ACLs
OPTIONAL MATCH (controller)<-[:GENERATEDBY]-(acl:ACL)
WITH controller, managed_pods, pod_namespaces,
     count(DISTINCT acl) AS generated_acls

// Count generated NATs
OPTIONAL MATCH (controller)<-[:GENERATEDBY]-(nat:NAT)
WITH controller, managed_pods, pod_namespaces,
     generated_acls,
     count(DISTINCT nat) AS generated_nats

// Count generated LoadBalancers
OPTIONAL MATCH (controller)<-[:GENERATEDBY]-(lb:LoadBalancer)
WITH controller, managed_pods, pod_namespaces,
     generated_acls, generated_nats,
     count(DISTINCT lb) AS generated_lbs

RETURN controller.name AS controller,
       controller.layer AS controller_type,
       controller.file_path AS source_code,
       {
           managed_pods: managed_pods,
           sample_namespaces: pod_namespaces,
           generated_acls: generated_acls,
           generated_nats: generated_nats,
           generated_lbs: generated_lbs,
           total_resources: managed_pods + generated_acls + generated_nats + generated_lbs
       } AS runtime_resources,
       CASE
           WHEN managed_pods + generated_acls + generated_nats + generated_lbs = 0
               THEN 'IDLE - No runtime resources'
           WHEN managed_pods + generated_acls + generated_nats + generated_lbs < 10
               THEN 'ACTIVE - Low resource count'
           WHEN managed_pods + generated_acls + generated_nats + generated_lbs < 50
               THEN 'ACTIVE - Moderate resource count'
           ELSE 'ACTIVE - High resource count'
       END AS operational_status

ORDER BY runtime_resources.total_resources DESC, controller.name

// Example output:
//   controller: pod-zone
//   controller_type: ZoneController
//   source_code: go-controller/pkg/ovn/controller/zone_pods.go
//   runtime_resources:
//     managed_pods: 25
//     sample_namespaces: [default, kube-system, openshift-dns]
//     generated_acls: 0
//     generated_nats: 0
//     generated_lbs: 0
//     total_resources: 25
//   operational_status: ACTIVE - Moderate resource count
//
//   controller: network-policy-zone
//   controller_type: ZoneController
//   source_code: go-controller/pkg/ovn/controller/networkpolicy/zone.go
//   runtime_resources:
//     managed_pods: 0
//     generated_acls: 42
//     generated_nats: 0
//     generated_lbs: 0
//     total_resources: 42
//   operational_status: ACTIVE - Moderate resource count
//
// Value: One query shows operational state of all 38 controllers:
//   - Which are active vs idle
//   - What each controller is responsible for
//   - Resource distribution across controllers
