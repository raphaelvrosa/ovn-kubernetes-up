# Test Coverage Matrix

> **Generated**: 2026-06-30

> **Controllers Analyzed**: 38

> **Auto-generated**: Regenerate with `python3 docs/scripts/generate-coverage-matrix.py`


---

## Overview

This matrix shows test coverage across all OVN-Kubernetes controllers.


**Coverage Statistics**:

- **Total Controllers**: 38
- **With Unit Tests**: 24 (63%)
- **With Integration Tests**: 7 (18%)
- **With E2E Tests**: 14 (37%)
- **Full Coverage** (all 3 types): 5 (13%)
- **No Tests**: 9 (24%)


---

## Tier 1: Cluster Manager (12 controllers)


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| Default Network Cluster | ✅ (7 files) | ❌ | ❌ | 33% |
| DNS Name Resolver | ✅ (2 files) | ❌ | ❌ | 33% |
| EgressIP Cluster | ✅ (7 files) | ❌ | ✅ (1 suites) | 67% |
| EgressService Cluster | ❌ (0 files) | ❌ | ✅ (1 suites) | 33% |
| EndpointSlice Mirror | ✅ (2 files) | ❌ | ❌ | 33% |
| Network Connect Cluster | ✅ (4 files) | ❌ | ✅ (3 suites) | 67% |
| Route Advertisements | ✅ (2 files) | ❌ | ✅ (5 suites) | 67% |
| User Defined Network Cluster | ✅ (3 files) | ❌ | ✅ (1 suites) | 67% |
| Zone Cluster | ✅ (7 files) | ❌ | ❌ | 33% |
| (Node/Zone Handlers) | ✅ (in cluster) | ❌ | ❌ | 33% |
| (Subnet Allocation) | ✅ (in cluster) | ❌ | ❌ | 33% |
| (Leader Election) | ✅ (in cluster) | ❌ | ❌ | 33% |

## Tier 2: Zone Controllers (17 controllers)


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| Admin Network Policy | ✅ (3 files) | ✅ (1 uses) | ✅ (1 suites) | 100% |
| APB Route Zone | ✅ (5 files) | ❌ | ❌ | 33% |
| Baseline Admin Network Policy | ✅ (3 files) | ✅ (1 uses) | ✅ (1 suites) | 100% |
| Default Network Zone | ✅ (6 files) | ✅ (3 uses) | ❌ | 67% |
| EgressFirewall | ✅ (2 files) | ✅ (0 uses) | ✅ (2 suites) | 100% |
| EgressIP Zone | ❌ (0 files) | ❌ | ✅ (1 suites) | 33% |
| EgressQoS | ❌ (0 files) | ❌ | ❌ | 0% |
| EgressService Zone | ❌ (0 files) | ❌ | ✅ (1 suites) | 33% |
| Multicast | ❌ (0 files) | ❌ | ❌ | 0% |
| Multi-Network Policy | ❌ (0 files) | ❌ | ❌ | 0% |
| Network Connect Zone | ✅ (5 files) | ✅ (11 uses) | ✅ (3 suites) | 100% |
| Network Policy | ❌ (0 files) | ❌ | ✅ (1 suites) | 33% |
| Services | ✅ (6 files) | ✅ (3 uses) | ✅ (3 suites) | 100% |
| UDN Enabled Services | ❌ (0 files) | ❌ | ❌ | 0% |
| UDN Layer2 Zone | ❌ (0 files) | ❌ | ✅ (1 suites) | 33% |
| UDN Layer3 Zone | ❌ (0 files) | ❌ | ✅ (1 suites) | 33% |
| UDN Localnet Zone | ❌ (0 files) | ❌ | ❌ | 0% |
| Unidling | ❌ (0 files) | ❌ | ❌ | 0% |
| Zone Chassis Handler | ✅ (in zone) | ❌ | ❌ | 33% |
| Zone Interconnect Handler | ✅ (in zone) | ❌ | ❌ | 33% |

## Tier 3: Node Controllers (9 controllers)


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| APB Route Node | ✅ (16 files) | ❌ | ❌ | 33% |
| CNI Server | ✅ (10 files) | ✅ (0 uses) | ❌ | 67% |
| Default Node Network | ✅ (16 files) | ❌ | ❌ | 33% |
| EgressIP Node | ✅ (16 files) | ❌ | ✅ (1 suites) | 67% |
| EgressService Node | ❌ (0 files) | ❌ | ❌ | 0% |
| EVPN Node | ❌ (0 files) | ❌ | ❌ | 0% |
| EVPN Pod | ❌ (0 files) | ❌ | ❌ | 0% |
| Gateway Manager | ✅ (16 files) | ❌ | ❌ | 33% |
| UserDefinedNode Network | ❌ (0 files) | ❌ | ❌ | 0% |

---

## Coverage by Tier

| Tier | Controllers | Unit Tests | Integration | E2E Tests | Avg Coverage |
|------|-------------|------------|-------------|-----------|--------------|
| **Cluster Manager** | 12 | 10 (83%) | 0 (0%) | 6 (50%) | 39% |
| **Zone Controllers** | 17 | 10 (59%) | 5 (29%) | 8 (47%) | 38% |
| **Node Controllers** | 9 | 4 (44%) | 1 (11%) | 1 (11%) | 22% |
| **Total** | **38** | **24 (63%)** | **7 (18%)** | **14 (37%)** | **33%** |

---

## High Priority Gaps

**Controllers with NO tests** (9 controllers):

**Zone Controllers** (6):
- EgressQoS
- Multicast
- Multi-Network Policy
- UDN Enabled Services
- UDN Localnet Zone
- Unidling

**Node Controllers** (3):
- EgressService Node
- EVPN Node
- EVPN Pod
- UserDefinedNode Network

**Recommendation**: Priority for test development (especially EgressQoS, EVPN controllers)

---

## Legend


- **Unit Tests**: `*_test.go` files in controller package
- **Integration**: Tests using OVSDB harness (libovsdbtest)
- **E2E Tests**: End-to-end tests in `test/e2e/` directory
- **Coverage**: Percentage of test types present (Unit + Integration + E2E) / 3


**Coverage Levels**:
- **100%**: All 3 test types present
- **67%**: 2 of 3 test types present
- **33%**: 1 of 3 test types present
- **0%**: No tests


---

## See Also


- [Gap Analysis](gaps.md) - Coverage gaps and recommendations
- [Testing Documentation](../index.md) - Testing patterns and guides
- [Controller Documentation](../../controllers/index.md) - Controller implementation details


---

## Document Control


| Version | Date | Generator | Changes |
|---------|------|-----------|---------|
| 1.0 | 2026-04-28 | generate-coverage-matrix.py | Initial coverage matrix (Week 16) |
| 1.1 | 2026-06-30 | Manual update | Updated for 38 controllers (Phase 3R) |
