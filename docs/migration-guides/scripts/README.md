# Migration Helper Scripts

## `check-version-compatibility.sh`

Compares the `k8s.ovn.org` CRD API versions served by a cluster with the
versions defined in this repository (see [API Versions](../api-versions.md)).

The script:

- prints the Kubernetes server version and, when an `ovnkube-node` pod is
  found, the `ovnkube` and `ovn-nbctl` versions reported by its
  `ovnkube-controller` container;
- reports each CRD that is not installed, and each CRD that does not serve the
  expected version;
- flags the CRDs whose expected version is an alpha version;
- with `--detailed`, also prints the served versions of each CRD and the number
  of objects of each kind.

It reads from the cluster only and does not modify anything.

**Usage**:

```bash
./check-version-compatibility.sh [--detailed] [-n <namespace>]
```

**Options**:

- `--detailed`: show the served versions of each CRD and the object counts
- `-n, --namespace <namespace>`: namespace of the OVN-Kubernetes pods
  (default: `ovn-kubernetes`)
- `-h, --help`: show the help message

**Requirements**:

- `kubectl` with access to the cluster
- `bash` 4 or newer

**Exit codes**:

- `0`: every CRD is installed and serves the expected version
- `1`: a CRD is missing or does not serve the expected version
- `2`: `kubectl` is missing, the cluster is unreachable, or an option is invalid

**Limitations**:

- The expected versions are a list inside the script. Update the list when a
  CRD is added or its version changes.
- A CRD that is not installed is reported as an error even when the feature it
  belongs to is not in use.
- The pod lookup assumes the `app=ovnkube-node` label and the
  `ovnkube-controller` container used by the Helm chart in
  `helm/ovn-kubernetes`. When no such pod is found, the component versions are
  skipped and the CRD check still runs.

## Validating manifests

To validate manifests against the schema and validation rules of the CRDs
installed in a cluster, use a server-side dry run:

```bash
kubectl apply --dry-run=server -f manifest.yaml
```
