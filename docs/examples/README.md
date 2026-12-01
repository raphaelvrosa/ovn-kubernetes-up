# OVN-Kubernetes Example Manifests Library

**Comprehensive collection of tested YAML manifests for OVN-Kubernetes CRDs**

This library provides ready-to-use examples for all OVN-Kubernetes Custom Resource Definitions (CRDs), organized by feature, scenario, and complexity level.

---

## Quick Start

### By Complexity Level

**New to OVN-Kubernetes? Start here:**

- [**Basic Examples**](by-complexity/basic/) - Simple, single-feature examples
  - [Simple Egress Firewall](by-complexity/basic/simple-egressfirewall.yaml) - Block all egress except specific service

- [**Intermediate Examples**](by-complexity/intermediate/) - Combining 2-3 features
  - *More examples coming soon*

- [**Advanced Examples**](by-complexity/advanced/) - Complex, production-ready scenarios
  - [Comprehensive QoS](by-complexity/advanced/comprehensive-qos.yaml) - Multi-tier traffic prioritization with bandwidth limits

---

## By Feature (CRD Type)

### Egress Features

#### EgressIP
*Assign predictable source IPs to namespace/pod egress traffic*

- [Basic: Single EgressIP](by-feature/egressip/basic-single-ip.yaml) - Simple egress IP assignment for namespace
- [HA: Multiple EgressIPs](by-feature/egressip/ha-multiple-ips.yaml) - High-availability with automatic failover

**Use Cases**: External service allowlisting, compliance requirements, source IP identity

**Related Docs**: [EgressIP API Reference](../api-reference/crds/egressip.md)

---

#### EgressFirewall
*Namespace-level egress ACLs with DNS support*

- [Simple Firewall](by-complexity/basic/simple-egressfirewall.yaml) - Block all egress except specific service
- [Allow Specific CIDR](by-feature/egressfirewall/basic-allow-specific-cidr.yaml) - Restrict to corporate network and approved services

**Use Cases**: Security compliance, prevent data exfiltration, restrict egress

**Related Docs**: [EgressFirewall API Reference](../api-reference/crds/egressfirewall.md)

---

#### EgressQoS
*DSCP marking for traffic prioritization*

- [VoIP Priority](by-feature/egressqos/basic-voip-priority.yaml) - High-priority DSCP marking for VoIP traffic
- Part of [Comprehensive QoS](by-complexity/advanced/comprehensive-qos.yaml) and [EgressIP + QoS](by-complexity/intermediate/egressip-with-qos.yaml)

**Use Cases**: Traffic prioritization, SLA enforcement, QoS policies

**Related Docs**: [EgressQoS API Reference](../api-reference/crds/egressqos.md)

---

#### EgressService
*Service-level source IP (overrides EgressIP)*

- [LoadBalancer IP as Source](by-feature/egressservice/basic-loadbalancer-ip.yaml) - Use Service LoadBalancer IP for egress

**Use Cases**: Service identity, LoadBalancer IP as source IP

**Related Docs**: [EgressService API Reference](../api-reference/crds/egressservice.md)

---

#### NetworkQoS (Alpha)
*DSCP marking + bandwidth policing*

- [Bandwidth Limiting](by-feature/networkqos/basic-bandwidth-limiting.yaml) - Rate limit S3 uploads
- [Comprehensive QoS](by-complexity/advanced/comprehensive-qos.yaml) - Multi-tier prioritization with rate limiting

**Use Cases**: Bandwidth limits, traffic shaping, advanced QoS

**Related Docs**: [NetworkQoS API Reference](../api-reference/crds/networkqos.md)

---

### Network Features

#### UserDefinedNetwork
*Namespace-scoped secondary networks (Layer2/Layer3/Localnet)*

**CRD-based (k8s.ovn.org/v1)**:
- [Basic Layer3 Primary](by-feature/userdefinednetwork/basic-layer3-primary.yaml) - Simple Layer3 network for tenant

**NetworkAttachmentDefinition-based (k8s.cni.cncf.io/v1)**:

*Layer2 Topology* (cluster-wide switch, flat network):
- [Layer2 Basic NAD](by-feature/userdefinednetwork/layer2-basic-nad.yaml) - Basic Layer2 UDN with pod and service examples
- [Layer2 with Persistent IPs](by-feature/userdefinednetwork/layer2-with-persistent-ips.yaml) - StatefulSet with IPAMClaim for persistent IPs

*Layer3 Topology* (per-node switches, routed):
- [Layer3 Basic NAD](by-feature/userdefinednetwork/layer3-basic-nad.yaml) - Per-node subnet allocation with cluster router
- [Layer3 Primary UDN](by-feature/userdefinednetwork/layer3-primary-udn.yaml) - Primary role UDN with Join Switch (network segmentation)

*Localnet Topology* (direct physical network):
- [Localnet Basic NAD](by-feature/userdefinednetwork/localnet-basic-nad.yaml) - VLAN 100 with bridge mapping, physical network access
- [Localnet External IPAM](by-feature/userdefinednetwork/localnet-external-ipam.yaml) - Whereabouts IPAM to avoid DHCP conflicts

**Use Cases**: Multi-tenancy, network isolation, secondary networks, physical network connectivity, persistent IPs

**Related Docs**: 
- [UserDefinedNetwork API Reference](../api-reference/crds/userdefinednetwork.md)
- [Layer2 UDN Controller](../controllers/ovn-controller/udn-layer2-network-controller.md)
- [Layer3 UDN Controller](../controllers/ovn-controller/udn-layer3-network-controller.md)
- [Localnet UDN Controller](../controllers/ovn-controller/udn-localnet-network-controller.md)
- [Layer2 Traffic Flows](../traffic-flows/advanced-flows/udn-layer2-traffic.md)
- [Layer3 Traffic Flows](../traffic-flows/advanced-flows/udn-layer3-traffic.md)
- [Localnet Traffic Flows](../traffic-flows/advanced-flows/udn-localnet-traffic.md)

---

#### ClusterUserDefinedNetwork
*Cluster-scoped shared networks across namespaces*

- [Shared Layer3 Network](by-feature/clusteruserdefinednetwork/basic-shared-layer3.yaml) - Multi-namespace monitoring network
- [EVPN Setup](by-scenario/evpn-integration/complete-evpn-setup.yaml) - EVPN-enabled network with VTEP
- [Tenant Isolation](by-scenario/multi-tenancy/tenant-isolation.yaml) - Multiple isolated tenant networks

**Use Cases**: Shared networks, multi-namespace networks, EVPN integration

**Related Docs**: [ClusterUserDefinedNetwork API Reference](../api-reference/crds/clusteruserdefinednetwork.md)

---

#### ClusterNetworkConnect
*UDN interconnection via connect subnets*

- [Basic Pod-to-Pod](by-feature/clusternetworkconnect/basic-pod-to-pod.yaml) - Connect two UDNs

**Use Cases**: Inter-UDN communication, service mesh across networks

**Related Docs**: [ClusterNetworkConnect API Reference](../api-reference/crds/clusternetworkconnect.md)

---

### External Routing

#### RouteAdvertisements
*BGP advertisement of pod networks and EgressIPs*

- [EgressIP Advertisement](by-feature/routeadvertisements/basic-egressip-advertisement.yaml) - Advertise EgressIPs via BGP
- [Pod Network Advertisement](by-scenario/bgp-routing/pod-network-advertisement.yaml) - Complete BGP setup

**Use Cases**: BGP routing, external network integration, bare-metal

**Related Docs**: [RouteAdvertisements API Reference](../api-reference/crds/routeadvertisements.md)

---

#### AdminPolicyBasedExternalRoute
*Namespace-based external gateway routing with BFD*

- [Static Gateway with BFD](by-feature/adminpolicybasedexternalroute/static-gateway-with-bfd.yaml) - External routing with health checks

**Use Cases**: External gateway routing, multi-homed networking, BFD health checks

**Related Docs**: [AdminPolicyBasedExternalRoute API Reference](../api-reference/crds/adminpolicybasedexternalroute.md)

---

### EVPN Features

#### VTEP
*VXLAN tunnel endpoints for EVPN*

- [Basic IPv4 VTEP](by-feature/vtep/basic-ipv4-unmanaged.yaml) - VTEP configuration for EVPN
- [EVPN Setup](by-scenario/evpn-integration/complete-evpn-setup.yaml) - VTEP + ClusterUserDefinedNetwork

**Use Cases**: EVPN fabric integration, Layer 2 stretching, VM migration

**Related Docs**: [VTEP API Reference](../api-reference/crds/vtep.md)

---

## By Scenario

### Multi-Tenancy

- [**Complete Tenant Isolation**](by-scenario/multi-tenancy/tenant-isolation.yaml) - Isolated networks, EgressIPs, firewalls, and QoS per tenant

**Features Used**: ClusterUserDefinedNetwork, EgressIP, EgressFirewall, EgressQoS

**Use Case**: SaaS platform with strict tenant isolation

---

### High Availability

- [**EgressIP Failover**](by-scenario/high-availability/egressip-failover.yaml) - Automatic failover on node failure

**Features Used**: EgressIP with multiple IPs

**Use Case**: Production workloads requiring guaranteed egress IP

---

### EVPN Integration

- [**Complete EVPN Setup**](by-scenario/evpn-integration/complete-evpn-setup.yaml) - VTEP + EVPN-enabled ClusterUserDefinedNetwork

**Features Used**: VTEP, ClusterUserDefinedNetwork (EVPN transport)

**Use Case**: Connect Kubernetes UDNs to external EVPN datacenter fabric

---

### BGP Routing

- [**Pod Network Advertisement**](by-scenario/bgp-routing/pod-network-advertisement.yaml) - Complete BGP setup with FRRConfiguration and RouteAdvertisements

**Features Used**: FRRConfiguration, RouteAdvertisements, EgressIP

**Use Case**: Bare-metal clusters with BGP infrastructure

---

### Bare-Metal Deployment

- [**Complete BGP Setup**](by-scenario/bare-metal/complete-bgp-setup.yaml) - Full BGP configuration with dual TOR switch peering

**Features Used**: FRRConfiguration, RouteAdvertisements (PodNetwork + EgressIP), EgressIP

**Use Case**: On-premises bare-metal cluster with external routing integration

---

### Cloud Deployment

- [**EgressIP with Cloud LoadBalancer**](by-scenario/cloud-deployment/egressip-with-cloud-loadbalancer.yaml) - Cloud-native egress IP with firewall and QoS

**Features Used**: EgressIP, EgressFirewall, EgressQoS

**Use Case**: AWS/Azure/GCP cluster requiring IP allowlisting for external SaaS

---

### Edge Computing

- [**Low-Latency Networking**](by-scenario/edge-computing/low-latency-networking.yaml) - NoOverlay transport with comprehensive QoS for edge workloads

**Features Used**: ClusterUserDefinedNetwork (NoOverlay), NetworkQoS, EgressIP, RouteAdvertisements

**Use Case**: Edge cluster for real-time processing (IoT, video analytics, industrial automation)

---

## Example Categories

### By Use Case

| Use Case | Examples |
|----------|----------|
| **External service allowlisting** | [EgressIP Basic](by-feature/egressip/basic-single-ip.yaml), [EgressIP HA](by-feature/egressip/ha-multiple-ips.yaml) |
| **Security compliance** | [Simple Firewall](by-complexity/basic/simple-egressfirewall.yaml), [Tenant Isolation](by-scenario/multi-tenancy/tenant-isolation.yaml) |
| **Traffic prioritization** | [Comprehensive QoS](by-complexity/advanced/comprehensive-qos.yaml) |
| **Multi-tenancy** | [Tenant Isolation](by-scenario/multi-tenancy/tenant-isolation.yaml) |
| **EVPN fabric integration** | [EVPN Setup](by-scenario/evpn-integration/complete-evpn-setup.yaml) |
| **BGP routing** | [Pod Network Advertisement](by-scenario/bgp-routing/pod-network-advertisement.yaml) |
| **High availability** | [EgressIP Failover](by-scenario/high-availability/egressip-failover.yaml) |
| **Inter-UDN communication** | [ClusterNetworkConnect Basic](by-feature/clusternetworkconnect/basic-pod-to-pod.yaml) |

### By Deployment Type

| Deployment | Relevant Examples |
|------------|-------------------|
| **Cloud (AWS, Azure, GCP)** | EgressIP, EgressFirewall, EgressQoS |
| **Bare-metal** | RouteAdvertisements, BGP routing |
| **Edge computing** | UserDefinedNetwork, NetworkQoS |
| **Hybrid cloud** | EVPN integration, RouteAdvertisements |

---

## Validation

All examples are validated using the included validator script:

```bash
cd docs/examples
python3 validate-examples.py .
```

The validator checks:
- ✅ YAML syntax
- ✅ API version and kind
- ✅ Required fields
- ✅ CIDR and IP formats
- ✅ Field value ranges (DSCP, priority, etc.)

---

## Contributing Examples

When adding new examples:

1. **Follow the naming convention**:
   - `{feature}-{description}.yaml` (e.g., `egressip-ha-multiple.yaml`)

2. **Include metadata comments**:
   ```yaml
   # Title: Brief description
   # Complexity: Basic|Intermediate|Advanced
   # Scenario: Descriptive scenario name
   # Use Case: Real-world use case
   ```

3. **Add inline comments**:
   - Explain non-obvious configurations
   - Document expected results
   - Include verification commands

4. **Validate before committing**:
   ```bash
   python3 validate-examples.py path/to/example.yaml
   ```

5. **Update this index** with the new example

---

## Example Structure

Each example includes:

1. **Header comments**: Complexity, scenario, use case
2. **YAML manifests**: Complete, ready-to-apply resources
3. **Expected results**: What should happen after applying
4. **Verification commands**: How to check if it worked

Example template:

```yaml
# Feature Name: Description
# Complexity: Basic
# Scenario: Simple scenario
# Use Case: Real-world use case

apiVersion: k8s.ovn.org/v1
kind: ExampleCRD
metadata:
  name: example-name
spec:
  # Configuration here

# Expected Result:
# - What happens after applying
# - Observable behavior

# Verification:
# kubectl get ... # Check status
# kubectl exec ... # Test functionality
```

---

## Quick Reference

### Common Commands

```bash
# Apply an example
kubectl apply -f by-feature/egressip/basic-single-ip.yaml

# Check status
kubectl get egressip

# Describe resource
kubectl describe egressip <name>

# Verify configuration
# (see example-specific verification commands)

# Delete example
kubectl delete -f by-feature/egressip/basic-single-ip.yaml
```

### Troubleshooting

If an example doesn't work:

1. **Check CRD documentation**: Each example links to its CRD API reference
2. **Review validation**: Run the validator on the example
3. **Check logs**: `kubectl logs -n ovn-kubernetes ovnkube-node-<pod>`
4. **Consult troubleshooting**: Each CRD API reference has a troubleshooting section

---

## Example Statistics

| Category | Count |
|----------|-------|
| **Total Examples** | 28 |
| **Total YAML Documents** | 71 |
| **By Complexity** | |
| - Basic | 1 |
| - Intermediate | 2 |
| - Advanced | 3 |
| **By Feature** (All 11 CRDs covered) | |
| - EgressIP | 2 |
| - EgressFirewall | 1 |
| - EgressQoS | 1 |
| - EgressService | 1 |
| - NetworkQoS | 1 |
| - RouteAdvertisements | 1 |
| - VTEP | 1 |
| - UserDefinedNetwork | 7 (1 CRD-based, 6 NAD-based) |
| - ClusterUserDefinedNetwork | 1 |
| - ClusterNetworkConnect | 1 |
| - AdminPolicyBasedExternalRoute | 1 |
| **By Scenario** | |
| - Multi-tenancy | 1 |
| - High-availability | 1 |
| - EVPN integration | 1 |
| - BGP routing | 1 |
| - Bare-metal | 1 |
| - Cloud deployment | 1 |
| - Edge computing | 1 |

---

## Related Documentation

- [**CRD API References**](../api-reference/crds/) - Complete API specifications
- [**Traffic Flows**](../traffic-flows/) - Detailed packet flow documentation
- [**Controller Documentation**](../controllers/) - Controller internals

---

## Changelog

| Version | Date | Changes |
|---------|------|---------|
| 1.2 | 2026-05-05 | UDN NAD examples expansion |
|  |  | - 28 examples across all 11 CRDs (71 YAML documents) |
|  |  | - 6 new UDN NetworkAttachmentDefinition examples added |
|  |  | - Layer2 topology examples (basic NAD, persistent IPs) |
|  |  | - Layer3 topology examples (basic NAD, primary UDN with Join Switch) |
|  |  | - Localnet topology examples (basic NAD, Whereabouts IPAM) |
|  |  | - Linked to UDN controller and traffic flow documentation |
| 1.1 | 2026-04-20 | Complete coverage update (Week 23) |
|  |  | - 22 examples across all 11 CRDs (54 YAML documents) |
|  |  | - All by-feature directories populated (11/11 CRDs) |
|  |  | - All by-scenario directories populated (7 scenarios) |
|  |  | - Bare-metal, cloud deployment, edge computing scenarios added |
|  |  | - 100% validation pass rate |
| 1.0 | 2026-04-20 | Initial example library (Week 23) |
|  |  | - 12 examples across features and scenarios |
|  |  | - Validator script with YAML/API validation |
|  |  | - Organized by feature, scenario, and complexity |
