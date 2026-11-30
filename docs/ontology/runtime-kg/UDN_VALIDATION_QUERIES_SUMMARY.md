# UDN Validation Queries Summary

**Date:** 2026-05-10  
**Status:** ✅ COMPLETE  
**Location:** `queries/validation/udn/`

## Overview

Implemented 4 validation queries based on UDN runtime ontology rules defined in `schema/handwritten/udn-runtime.ttl`. These queries detect User Defined Network (UDN) misconfigurations and infrastructure problems.

## Validation Queries Implemented

### 1. Layer3 UDN Must Have Router (`layer3_udn_must_have_router.py`)

**Invariant:** Every Layer3 UDN must have router ports for routing

**Severity:** CRITICAL

**Description:**  
Layer3 UDNs provide IP routing between pods and external networks. This requires router ports (jtor, stor, etor-GR) to be created. Without routers, pods cannot communicate.

**Detection:**
```cypher
MATCH (udn:UserDefinedNetwork {topology: 'Layer3'})
      -[:HAS_NAD]->(nad:NetworkAttachmentDefinition)
WHERE NOT EXISTS {
    MATCH (nad)<-[:BELONGS_TO_UDN]-(ls:LogicalSwitch)
          -[:HAS_LSP]->(lsp:LogicalSwitchPort {type: 'router'})
}
RETURN udn.namespace, udn.name, udn.topology, udn.subnets, nad.network_name
```

**Expected Infrastructure:**
- jtor (join-to-router) - Connects join switch to cluster router
- stor (switch-to-router) - Connects local switches to UDN router
- etor-GR (external gateway router) - External connectivity

**Remediation:**
- Check cluster-network-operator logs for UDN setup errors
- Verify OVN logical router creation succeeded
- Review UDN CRD status field for error messages
- Delete and recreate UDN if router infrastructure is corrupted

---

### 2. UDN Must Have NAD (`udn_must_have_nad.py`)

**Invariant:** Every UDN must have a NetworkAttachmentDefinition

**Severity:** CRITICAL

**Description:**  
NetworkAttachmentDefinitions (NADs) provide the CNI configuration that Multus uses to attach pods to secondary networks (UDNs). Without a NAD, pods cannot attach to the UDN.

**Detection:**
```cypher
MATCH (udn:UserDefinedNetwork)
WHERE NOT EXISTS {
    MATCH (udn)-[:HAS_NAD]->(nad:NetworkAttachmentDefinition)
}
RETURN udn.namespace, udn.name, udn.topology, udn.role, udn.subnets
```

**Expected Behavior:**
- NAD auto-created by clustermanager-nad-controller
- NAD has same name and namespace as UDN
- NAD contains CNI configuration with network name, ID, and subnets

**Remediation:**
- Check clustermanager-nad-controller logs
- Verify NAD exists in same namespace as UDN
- Check UDN status field for NAD creation errors
- Verify NAD name matches UDN name

---

### 3. UDN Subnets Must Not Overlap (`udn_subnets_must_not_overlap.py`)

**Invariant:** UDN subnet ranges should not overlap to prevent routing conflicts

**Severity:** WARNING

**Description:**  
Overlapping subnets between UDNs can cause ambiguous routing decisions, IP address conflicts, and unpredictable traffic flows, especially when ClusterNetworkConnect is used for cross-UDN routing.

**Detection:**
```cypher
MATCH (udn1:UserDefinedNetwork)
MATCH (udn2:UserDefinedNetwork)
WHERE udn1.namespace + '/' + udn1.name < udn2.namespace + '/' + udn2.name
  AND size(udn1.subnets) > 0
  AND size(udn2.subnets) > 0
RETURN udn1.namespace, udn1.name, udn1.subnets,
       udn2.namespace, udn2.name, udn2.subnets
```

**Python Processing:**
- Uses `ipaddress` library to check actual CIDR overlap
- Detects overlaps like `103.103.0.0/16` and `103.103.100.0/24`
- Reports all overlapping subnet pairs

**Remediation:**
- Review UDN subnet allocations across all namespaces
- Choose non-overlapping CIDR blocks for each UDN
- Update UDN spec with new subnet
- Consider using an IPAM system for subnet allocation
- Document subnet allocations to prevent future conflicts

---

### 4. Transit Switch Required for Multi-Node (`transit_switch_required_multi_node.py`)

**Invariant:** UDNs with pods on multiple nodes must have a transit switch

**Severity:** CRITICAL

**Description:**  
Transit switches enable cross-node pod communication within a UDN by connecting remote tunnel ports from each node via GENEVE/STT tunnels. Without a transit switch, pods on different nodes cannot communicate even though they're in the same UDN.

**Detection:**
```cypher
MATCH (udn:UserDefinedNetwork)-[:HAS_NAD]->(nad:NetworkAttachmentDefinition)
OPTIONAL MATCH (nad)<-[:BELONGS_TO_UDN]-(node_ls:LogicalSwitch)
WHERE node_ls.name =~ '.*_ip-.*'
WITH udn, nad, count(DISTINCT node_ls) as node_count
WHERE node_count > 1
  AND NOT EXISTS {
      MATCH (nad)<-[:BELONGS_TO_UDN]-(transit_ls:LogicalSwitch)
      WHERE transit_ls.name CONTAINS 'transit_switch'
  }
RETURN udn.namespace, udn.name, udn.topology, nad.network_name, node_count
```

**Expected Infrastructure:**
- Transit switch: `{network}_transit_switch`
- Remote tunnel ports from each node
- GENEVE encapsulation using join subnet
- tstor (transit-switch-to-router) ports

**Remediation:**
- Check UDN status for errors
- List all switches: `ovn-nbctl ls-list | grep {network}`
- Verify transit switch exists and has remote ports
- Check cluster-network-operator logs for transit switch creation errors
- Delete and recreate UDN if transit infrastructure is missing

---

## Test Results

All validation queries tested successfully against loaded must-gather data:

```
================================================================================
UDN VALIDATION TESTS
================================================================================

Validation: layer3_udn_must_have_router
  Status: PASS
  Violations: 0
  Execution Time: 8.68ms
  ✓ No violations found

Validation: udn_must_have_nad
  Status: PASS
  Violations: 0
  Execution Time: 1.77ms
  ✓ No violations found

Validation: udn_subnets_must_not_overlap
  Status: PASS
  Violations: 0
  Execution Time: 1.88ms
  ✓ No violations found

Validation: transit_switch_required_multi_node
  Status: PASS
  Violations: 0
  Execution Time: 105.97ms
  ✓ No violations found

================================================================================
UDN VALIDATION TESTS COMPLETE
================================================================================
```

**Result:** All queries pass for the healthy test cluster with blue/green/colored-enterprise UDNs.

---

## File Structure

```
queries/validation/udn/
├── __init__.py                              # Module exports
├── layer3_udn_must_have_router.py          # Query 1: Router validation
├── udn_must_have_nad.py                    # Query 2: NAD existence validation
├── udn_subnets_must_not_overlap.py         # Query 3: Subnet overlap detection
├── transit_switch_required_multi_node.py   # Query 4: Transit switch validation
└── test_udn_validations.py                 # Test harness
```

---

## Integration with Validation Runner

These queries follow the standard `ValidationQuery` pattern from `queries/validation/base.py`:

1. Extend `InvariantValidation` base class
2. Implement `get_query_string()` for Cypher query
3. Implement `parse_results()` for violation parsing
4. Set `severity`, `category`, and `remediation_template`

**To integrate into the validation runner:**

Update `queries/validation/runner.py` to include UDN validations:

```python
from queries.validation.udn import (
    Layer3UDNMustHaveRouterValidation,
    UDNMustHaveNADValidation,
    UDNSubnetsMustNotOverlapValidation,
    TransitSwitchRequiredMultiNodeValidation,
)

# Add to validation suite
validations = [
    # ... existing validations ...
    Layer3UDNMustHaveRouterValidation(session),
    UDNMustHaveNADValidation(session),
    UDNSubnetsMustNotOverlapValidation(session),
    TransitSwitchRequiredMultiNodeValidation(session),
]
```

---

## Validation Coverage

| Ontology Rule | Query | Severity | Category |
|--------------|--------|----------|----------|
| udn:Layer3UDNMustHaveRouter | layer3_udn_must_have_router | CRITICAL | invariant |
| udn:UDNMustHaveNAD | udn_must_have_nad | CRITICAL | invariant |
| udn:UDNSubnetsMustNotOverlap | udn_subnets_must_not_overlap | WARNING | invariant |
| udn:TransitSwitchMustExistForMultiNodeUDN | transit_switch_required_multi_node | CRITICAL | invariant |

✅ **4/4 ontology validation rules implemented**

---

## Next Steps

1. ✅ **Implement UDN Validation Queries** - COMPLETE
2. **Integrate into Validation Runner** - Add to `queries/validation/runner.py`
3. **Pod→UDN Attachment Validation** - Requires pod annotation extraction
4. **Cross-UDN Routing Validation** - Requires ClusterNetworkConnect CRD extraction
5. **Performance Validation** - Large UDN with many nodes/pods
6. **Security Validation** - ACL rules for cross-UDN traffic

---

## Summary

Successfully implemented all 4 UDN validation queries based on ontology rules. These queries:

✅ Detect Layer3 UDNs without routing infrastructure  
✅ Identify UDNs missing NetworkAttachmentDefinitions  
✅ Detect subnet overlap conflicts between UDNs  
✅ Validate transit switch presence for multi-node UDNs  

All queries tested and passing on healthy test cluster with complete UDN infrastructure (blue, green, colored-enterprise networks).

**Status:** Ready for integration into automated validation pipeline.
