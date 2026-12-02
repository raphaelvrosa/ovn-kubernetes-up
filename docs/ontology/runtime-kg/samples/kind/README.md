# KIND must-gather sample

`must-gather/` was collected from a three-node KIND cluster (`ovn-control-plane`,
`ovn-worker`, `ovn-worker2`; interconnect, one zone per node) built from this
repository with multi-network, network segmentation, route advertisements and
EVPN enabled, in local gateway mode. It holds no secrets or config maps, only
KIND node names and addresses in the KIND (172.18.0.0/16), underlay
(172.19.0.0/16), BGP server (172.26.0.0/16), docker and OVN ranges.
`tests/test_kind_sample.py` parses it; `tests_neo4j/` loads it.

`workload.yaml` is what was applied before collecting: two pods on different
nodes behind a Service, a NetworkPolicy, an EgressFirewall, EgressIPs for the
`demo` namespace (172.18.0.200) and for the primary Layer3 UserDefinedNetwork
in `tenant-blue` (172.18.0.201), both assigned to `ovn-worker2`; a primary
Layer3 ClusterUserDefinedNetwork `green` advertised by the RouteAdvertisements
`green`; and an EVPN ClusterUserDefinedNetwork `red` (Layer2, MAC-VRF VNI
10100) on the Unmanaged VTEP `evpn-vtep`, advertised into VRF `red`. kind.sh
adds the RouteAdvertisements `default` and the FRRConfiguration `receive-all`.
`receive-all` also peers over IPv6, so in this IPv4 cluster those BGP sessions
stay `Active`.

## Regenerate

From the repository root (`kind.sh` needs `jinjanate` and `helm` on `PATH`,
and the inotify limits it checks; EVPN needs route advertisements and local
gateway mode):

```bash
(cd contrib && ./kind.sh -mne -nse -rae -evpn -gm local -adv)
kubectl --kubeconfig ~/ovn.conf label node ovn-worker2 k8s.ovn.org/egress-assignable=""
kubectl --kubeconfig ~/ovn.conf apply -f docs/ontology/runtime-kg/samples/kind/workload.yaml
for ns in demo tenant-blue tenant-green tenant-red; do
    kubectl --kubeconfig ~/ovn.conf wait --for=condition=Ready pod --all -n "$ns" --timeout=240s
done
rm -rf docs/ontology/runtime-kg/samples/kind/must-gather
python3 docs/ontology/runtime-kg/collector/collect_must_gather.py \
    --kubeconfig ~/ovn.conf --output docs/ontology/runtime-kg/samples/kind/must-gather
```

Check the result for host names, user names and addresses outside the ranges
above before committing it.

## Load into Neo4j

```bash
docker run -d --name ovnk-kg-neo4j -p 127.0.0.1:7474:7474 -p 127.0.0.1:7687:7687 \
    -e NEO4J_AUTH=neo4j/<password> neo4j:5.26-community
cd docs/ontology/runtime-kg
python3 loader/parse_must_gather.py --input samples/kind/must-gather --output /tmp/kind.cql
python3 loader/load_to_neo4j.py --input schema/neo4j_schema.cql --neo4j-password <password> --skip-auto-indexes
python3 loader/load_to_neo4j.py --input /tmp/kind.cql --neo4j-password <password>
```
