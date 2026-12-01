# Test Coverage Matrix

> **Generated**: 2026-12-01

> **Auto-generated**: Regenerate with `python3 docs/scripts/generate-coverage-matrix.py`


---

## Overview

This matrix shows test coverage across all OVN-Kubernetes controllers.


**Coverage Statistics**:

- **Total Controllers**: 47
- **With Unit Tests**: 47 (100%)
- **With Integration Tests**: 23 (49%)
- **With E2E Tests**: 31 (66%)
- **Full Coverage** (all 3 types): 18 (38%)
- **No Tests**: 0 (0%)


---

## Tier 1: Cluster Manager


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| DNS Name Resolver | ✅ (2 files) | ❌ | ❌ | 33% |
| Default Network Cluster | ✅ (2 files) | ❌ | ❌ | 33% |
| EgressIP Cluster | ✅ (1 files) | ❌ | ✅ (1 suites) | 67% |
| EgressService Cluster | ✅ (1 files) | ❌ | ✅ (1 suites) | 67% |
| EndpointSlice Mirror | ✅ (2 files) | ❌ | ✅ (18 suites) | 67% |
| Managed BGP | ✅ (1 files) | ❌ | ❌ | 33% |
| Network Connect Cluster | ✅ (4 files) | ❌ | ✅ (3 suites) | 67% |
| No-Overlay | ✅ (2 files) | ❌ | ✅ (1 suites) | 67% |
| Route Advertisements | ✅ (4 files) | ❌ | ✅ (11 suites) | 67% |
| Uplink Cluster | ✅ (1 files) | ❌ | ✅ (7 suites) | 67% |
| User Defined Network | ✅ (3 files) | ❌ | ✅ (18 suites) | 67% |
| VTEP | ✅ (2 files) | ❌ | ❌ | 33% |
| Zone Cluster (node allocation) | ✅ (1 files) | ❌ | ❌ | 33% |

## Tier 2: Zone Controllers


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| APB Route Master Controller | ✅ (5 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| Admin Network Policy Controller | ✅ (3 files) | ✅ (1 uses) | ✅ (2 suites) | 100% |
| Admin Policy Based External Route Controller | ✅ (5 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| Default Network Controller | ✅ (4 files) | ✅ (2 uses) | ❌ | 67% |
| Egress Firewall Controller | ✅ (2 files) | ✅ (0 uses) | ✅ (2 suites) | 100% |
| EgressIP Zone Controller | ✅ (3 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| EgressQoS Controller | ✅ (1 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| EgressService Zone Controller | ✅ (1 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| Layer2 UDN Network Controller | ✅ (6 files) | ✅ (2 uses) | ✅ (18 suites) | 100% |
| Layer3 UDN Network Controller | ✅ (1 files) | ✅ (0 uses) | ✅ (18 suites) | 100% |
| Localnet UDN Network Controller | ✅ (1 files) | ❌ | ✅ (2 suites) | 67% |
| Network Connect Controller | ✅ (6 files) | ✅ (25 uses) | ✅ (3 suites) | 100% |
| Network Policy Controller | ✅ (3 files) | ✅ (3 uses) | ✅ (2 suites) | 100% |
| Network QoS Controller | ✅ (5 files) | ✅ (1 uses) | ✅ (1 suites) | 100% |
| Node Controller | ✅ (2 files) | ❌ | ❌ | 33% |
| Route Import Controller | ✅ (2 files) | ❌ | ✅ (9 suites) | 67% |
| Services Controller | ✅ (6 files) | ✅ (4 uses) | ✅ (3 suites) | 100% |
| UDN Enabled Services Controller | ✅ (1 files) | ✅ (1 uses) | ❌ | 67% |
| Unidling Controller | ✅ (1 files) | ✅ (1 uses) | ✅ (1 suites) | 100% |
| UplinkState Controller | ✅ (1 files) | ❌ | ✅ (7 suites) | 67% |

## Tier 3: Node Controllers


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| APB Route Node Controller | ✅ (5 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| DPU Node Controller | ✅ (2 files) | ✅ (0 uses) | ✅ (1 suites) | 100% |
| Default Node Network Controller | ✅ (1 files) | ❌ | ❌ | 33% |
| EVPN Node Controller | ✅ (5 files) | ✅ (0 uses) | ❌ | 67% |
| EVPN Pod Controller | ✅ (5 files) | ✅ (0 uses) | ❌ | 67% |
| EgressIP Node Controller | ✅ (3 files) | ❌ | ✅ (1 suites) | 67% |
| EgressService Node Controller | ✅ (1 files) | ❌ | ✅ (1 suites) | 67% |
| Hybrid Overlay Node Controller | ✅ (3 files) | ❌ | ❌ | 33% |
| MAC Binding Node Controller | ✅ (5 files) | ✅ (10 uses) | ❌ | 67% |
| Management Port Device Controller | ✅ (1 files) | ❌ | ❌ | 33% |
| Uplink Node Controller | ✅ (1 files) | ✅ (0 uses) | ✅ (7 suites) | 100% |
| User Defined Node Network Controller | ✅ (1 files) | ✅ (0 uses) | ✅ (20 suites) | 100% |

## Network Manager


| Controller | Unit Tests | Integration | E2E Tests | Coverage |
|------------|------------|-------------|-----------|----------|
| NAD Controller | ✅ (3 files) | ❌ | ❌ | 33% |
| Network Controller | ✅ (1 files) | ❌ | ❌ | 33% |

---

## Legend


- **Unit Tests**: `*_test.go` files in the controller's package; in packages shared by several controllers, only files named after the controller's source files
- **Integration**: Tests using OVSDB harness (libovsdbtest)
- **E2E Tests**: suites in `test/e2e/` that carry a feature label mapped to the controller in `docs/controllers/controllers.yaml`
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
| - | 2026-12-01 | generate-coverage-matrix.py | Generated |
