# OVN-Kubernetes CRD API Versions

This page lists the API version of every `k8s.ovn.org` Custom Resource
Definition (CRD) shipped by this repository and shows how to check the versions
installed in a cluster.

The table is derived from the Go API packages under `go-controller/pkg/crd/`
and from the generated CRD manifests under `helm/ovn-kubernetes/crds/`. Check
those two places when in doubt; they are the source of truth.

## Current API versions

Every CRD defines exactly one version. That version is both served and stored.

| Kind | API version | Scope | Resource (plural) | Go API package | API reference |
|------|-------------|-------|-------------------|----------------|---------------|
| AdminPolicyBasedExternalRoute | `k8s.ovn.org/v1` | Cluster | `adminpolicybasedexternalroutes` | `go-controller/pkg/crd/adminpolicybasedroute/v1` | [spec](../api-reference/admin-epbr-api-spec.md) |
| ClusterNetworkConnect | `k8s.ovn.org/v1` | Cluster | `clusternetworkconnects` | `go-controller/pkg/crd/clusternetworkconnect/v1` | [spec](../api-reference/clusternetworkconnect-api-spec.md) |
| ClusterUserDefinedNetwork | `k8s.ovn.org/v1` | Cluster | `clusteruserdefinednetworks` | `go-controller/pkg/crd/userdefinednetwork/v1` | [spec](../api-reference/userdefinednetwork-api-spec.md) |
| EgressFirewall | `k8s.ovn.org/v1` | Namespaced | `egressfirewalls` | `go-controller/pkg/crd/egressfirewall/v1` | [spec](../api-reference/egress-firewall-api-spec.md) |
| EgressIP | `k8s.ovn.org/v1` | Cluster | `egressips` | `go-controller/pkg/crd/egressip/v1` | [spec](../api-reference/egress-ip-api-spec.md) |
| EgressQoS | `k8s.ovn.org/v1` | Namespaced | `egressqoses` | `go-controller/pkg/crd/egressqos/v1` | [spec](../api-reference/egress-qos-api-spec.md) |
| EgressService | `k8s.ovn.org/v1` | Namespaced | `egressservices` | `go-controller/pkg/crd/egressservice/v1` | [spec](../api-reference/egress-service-api-spec.md) |
| NetworkQoS | `k8s.ovn.org/v1alpha1` | Namespaced | `networkqoses` | `go-controller/pkg/crd/networkqos/v1alpha1` | [spec](../api-reference/network-qos-api-spec.md) |
| RouteAdvertisements | `k8s.ovn.org/v1` | Cluster | `routeadvertisements` | `go-controller/pkg/crd/routeadvertisements/v1` | [spec](../api-reference/routeadvertisements-api-spec.md) |
| Uplink | `k8s.ovn.org/v1alpha1` | Cluster | `uplinks` | `go-controller/pkg/crd/uplink/v1alpha1` | [spec](../api-reference/uplink-api-spec.md) |
| UplinkState | `k8s.ovn.org/v1alpha1` | Cluster | `uplinkstates` | `go-controller/pkg/crd/uplink/v1alpha1` | [spec](../api-reference/uplink-api-spec.md) |
| UserDefinedNetwork | `k8s.ovn.org/v1` | Namespaced | `userdefinednetworks` | `go-controller/pkg/crd/userdefinednetwork/v1` | [spec](../api-reference/userdefinednetwork-api-spec.md) |
| VTEP | `k8s.ovn.org/v1` | Cluster | `vteps` | `go-controller/pkg/crd/vtep/v1` | [spec](../api-reference/vtep-api-spec.md) |

Ten kinds are at `v1`. Three kinds are at `v1alpha1`: NetworkQoS, Uplink and
UplinkState.

## Version changes, deprecations and conversion

- No CRD has more than one version, so there is no version migration to
  perform and no migration guide exists yet.
- No CRD version is marked deprecated (there is no
  `+kubebuilder:deprecatedversion` marker in the API packages and no
  `deprecated` version in the manifests), and no field in the API types is
  documented as deprecated.
- No CRD configures a conversion webhook. If a second version of a kind is
  ever added, the change has to define how existing objects are converted.
- This repository does not define a deprecation policy or a compatibility
  guarantee specific to its CRD API versions. The general meaning of `v1` and
  `v1alpha1` follows the
  [Kubernetes API versioning conventions](https://kubernetes.io/docs/reference/using-api/#api-versioning):
  alpha APIs may change incompatibly.

A pull request that adds, changes or removes a CRD or an API field, or that
deprecates or removes functionality, must carry a release note, as described in
the [release documentation](../developer-guide/release.md#release-notes). The
[release notes](https://github.com/ovn-kubernetes/ovn-kubernetes/releases) are
therefore the place to look for API changes between releases.

## Checking installed API versions

List the OVN-Kubernetes CRDs and their versions:

```bash
kubectl get crd -o custom-columns=NAME:.metadata.name,VERSIONS:.spec.versions[*].name | grep k8s.ovn.org
```

Show the served versions of one CRD:

```bash
kubectl get crd networkqoses.k8s.ovn.org -o jsonpath='{.spec.versions[?(@.served==true)].name}'
```

The [check-version-compatibility.sh](scripts/check-version-compatibility.sh)
script runs this comparison for all kinds in the table above.

Using an API version that the CRD does not serve fails with an error such as
`no matches for kind "NetworkQoS" in version "k8s.ovn.org/v1"`. Use the version
from the table:

```yaml
apiVersion: k8s.ovn.org/v1alpha1
kind: NetworkQoS
metadata:
  name: example
  namespace: default
spec:
  # ...
```

To validate a manifest against the schema and the validation rules of the CRDs
installed in a cluster, without creating the object:

```bash
kubectl apply --dry-run=server -f manifest.yaml
```

## Related documentation

- [External requirements](../features/requirements.md): the OVN, Kubernetes and
  other dependency versions recommended for each OVN-Kubernetes release.
- [Release documentation](../developer-guide/release.md): release cadence,
  maintained releases and release notes.
- [API reference](../api-reference/introduction.md)
- [Migration guide template](migration-guide-template.md)

<!-- code-validated: d1130b92a 2026-12-01 -->
