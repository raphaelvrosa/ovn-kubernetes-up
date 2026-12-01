# OVN-Kubernetes Migration Guides

This directory is the place for guides that describe how to migrate
OVN-Kubernetes CRD resources from one API version to another.

No such migration exists today: every `k8s.ovn.org` CRD defines a single API
version, none is deprecated and none uses a conversion webhook. The directory
therefore contains only reference material and a template for future guides.

## Contents

| Document | Purpose |
|----------|---------|
| [API Versions](api-versions.md) | The API version of every `k8s.ovn.org` CRD and how to check the versions installed in a cluster |
| [Migration Guide Template](migration-guide-template.md) | Skeleton for writing a migration guide when a CRD gains a new API version |
| [check-version-compatibility.sh](scripts/check-version-compatibility.sh) | Compares the CRD versions served by a cluster with the versions in this repository; see the [scripts README](scripts/README.md) |

## Version requirements

The OVN, Kubernetes and other dependency versions recommended for each
OVN-Kubernetes release are listed in
[External requirements](../features/requirements.md). The release cadence and
the list of maintained releases are in the
[release documentation](../developer-guide/release.md).

## Adding a migration guide

1. Copy [migration-guide-template.md](migration-guide-template.md).
2. Replace all placeholders with information specific to the CRD.
3. Test every command and script in the guide.
4. Add the guide to the table above and update
   [API Versions](api-versions.md).

## Related documentation

- [API reference](../api-reference/introduction.md)
- [Example manifests](../examples/README.md)
