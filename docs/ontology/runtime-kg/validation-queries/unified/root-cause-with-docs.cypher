// Unified Query 3: Root Cause with Architectural Context
// ========================================================================
// Use Case: Incident response with auto-linked documentation
//
// Question: "Why can't pod A reach pod B, and where are the docs/source code?"
//
// This query bridges:
// - Runtime layer: Pod connectivity issue (ACL blocking traffic)
// - Architectural layer: Controller that generated the ACL
// - Architectural layer: Documentation and source code location
// - Bridge relationship: ACL -[:GENERATEDBY]-> Controller
//
// Value: Auto-link runtime issues to architectural context for faster resolution

// Parameters:
// :param source_pod => 'test-pod-worker1'
// :param source_namespace => 'default'

// Step 1: Find the source pod and its network path
MATCH (src_pod:Pod {name: $source_pod, namespace: $source_namespace})
      -[:MAPPEDTO]->(src_lsp:LogicalSwitchPort)

// Step 2: Find any blocking ACLs
MATCH (src_lsp)-[:PROTECTEDBY]->(acl:ACL)
WHERE acl.action = "drop" OR acl.action = "reject"

// Step 3: Bridge to architectural layer - find generating controller
OPTIONAL MATCH (acl)-[:GENERATEDBY]->(controller:Controller)

// Step 4: Get controller documentation
OPTIONAL MATCH (controller)-[:HAS_DOCUMENTATION]->(doc)

WITH src_pod,
     acl,
     controller,
     doc

RETURN {
    runtime_issue: {
        pod: src_pod.namespace + '/' + src_pod.name,
        pod_ip: src_pod.podIP,
        pod_phase: src_pod.phase,
        blocking_acl_match: acl.match,
        blocking_acl_action: acl.action,
        blocking_acl_priority: acl.priority
    },
    architectural_context: {
        responsible_controller: controller.name,
        controller_type: controller.layer,
        source_code_file: controller.file_path,
        documentation_url: doc.url,
        has_e2e_tests: EXISTS((controller)-[:HAS_E2E_TEST]->())
    },
    recommended_actions: CASE
        WHEN doc IS NOT NULL THEN ['Check docs: ' + doc.url, 'Review source: ' + controller.file_path]
        WHEN controller IS NOT NULL THEN ['Review source: ' + controller.file_path, 'File bug against ' + controller.name]
        ELSE ['Manual investigation required - ACL has no controller metadata']
    END
} AS diagnosis

// Example output:
//   runtime_issue:
//     pod: default/test-pod-worker1
//     pod_ip: 10.244.1.5
//     blocking_acl_match: "ip4.dst == 10.96.0.0/16"
//     blocking_acl_action: drop
//     blocking_acl_priority: 1000
//
//   architectural_context:
//     responsible_controller: network-policy-zone
//     controller_type: ZoneController
//     source_code_file: go-controller/pkg/ovn/controller/networkpolicy/zone.go
//     documentation_url: https://docs.ovn-kubernetes.io/networkpolicy
//     has_e2e_tests: true
//
//   recommended_actions:
//     - Check docs: https://docs.ovn-kubernetes.io/networkpolicy
//     - Review source: go-controller/pkg/ovn/controller/networkpolicy/zone.go
//
// Value: Instead of 2-4 hours debugging + searching for docs,
//        get root cause + docs link in <1 second
