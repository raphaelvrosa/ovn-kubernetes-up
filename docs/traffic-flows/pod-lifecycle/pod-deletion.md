# Pod Deletion Workflow

> **Last Updated**: 2026-04-17
> **Architecture Mode**: Interconnect Mode (Distributed)
> **Purpose**: Document pod deletion and network cleanup workflow

---

## Overview

Pod deletion in OVN-Kubernetes involves cleaning up all network resources created during pod creation:
- CNI DEL removes veth pair and releases netns
- Zone controller deletes Logical Switch Port from NBDB
- Zone controller releases IP/MAC back to allocator
- ovn-controller unbinds port and removes OVS flows

**Key Outcome**: All network resources cleaned up, IP/MAC available for reuse.

---

## High-Level Flow

```
┌──────────┐      ┌─────────────┐      ┌─────────────────┐      ┌──────────┐
│          │      │             │      │                 │      │          │
│ Kubelet  │─────>│  CNI Server │      │ Zone Controller │─────>│   NBDB   │
│          │ DEL  │ (ovnkube-   │      │ (ovnkube-       │Delete│          │
│          │      │  node)      │      │  controller)    │ LSP  │          │
└──────────┘      └─────────────┘      └─────────────────┘      └──────────┘
                         │                      │                      │
                         │ Remove veth,         │ Watch Pod Deletion   │
                         │ Cleanup netns        │                      │
                         ▼                      ▼                      ▼
                  ┌─────────────┐      ┌──────────────┐      ┌─────────────┐
                  │             │      │              │      │             │
                  │ OVS (br-int)│      │ IP Allocator │      │ ovn-        │
                  │             │      │              │      │ controller  │
                  └─────────────┘      └──────────────┘      └─────────────┘
                         │                      │                      │
                         │ Remove port          │ Release IP           │ Unbind port
                         ▼                      ▼                      ▼
                  ┌─────────────┐      ┌──────────────┐      ┌─────────────┐
                  │ veth deleted│      │ IP: 10.128.0.5│      │    SBDB     │
                  │             │      │ → available  │      │Port_Binding │
                  └─────────────┘      └──────────────┘      └─────────────┘
```

---

## Detailed Workflow

### Phase 1: Pod Deletion in Kubernetes

**Step 1.1**: User deletes Pod

```bash
kubectl delete pod nginx-pod

# Or:
kubectl delete -f pod.yaml
```

**Step 1.2**: API server marks Pod for deletion

```bash
# Pod gets deletionTimestamp
kubectl get pod nginx-pod -o yaml | grep deletionTimestamp
  deletionTimestamp: "2026-04-17T12:00:00Z"
```

**Step 1.3**: Kubelet begins pod termination

```bash
# Kubelet sends SIGTERM to container
# Waits for graceful shutdown (default: 30s)
# Then sends SIGKILL if still running
```

### Phase 2: CNI Plugin Invocation (DEL)

**Step 2.1**: Kubelet calls CNI plugin to clean up network

```bash
# CNI DEL call
CNI_COMMAND=DEL \
CNI_CONTAINERID=<container-id> \
CNI_NETNS=/var/run/netns/cni-1a2b3c4d \
CNI_IFNAME=eth0 \
CNI_PATH=/opt/cni/bin \
/opt/cni/bin/ovn-k8s-cni-overlay
```

**Step 2.2**: CNI plugin sends DEL request to CNI Server

The `ovn-k8s-cni-overlay` binary (`go-controller/cmd/ovn-k8s-cni-overlay/ovn-k8s-cni-overlay.go`) is a shim. Its DEL callback is `Plugin.CmdDel` in `go-controller/pkg/cni/cnishim.go`, which builds a request from the CNI arguments and posts it as JSON over HTTP to the CNI server's Unix socket (`/var/run/ovn-kubernetes/cni/ovn-cni-server.sock`):

```go
// go-controller/pkg/cni/cnishim.go
func (p *Plugin) doCNI(url string, req interface{}) ([]byte, error) {
    data, err := json.Marshal(req)
    // ...
    client := &http.Client{
        Transport: &http.Transport{
            Dial: func(_, _ string) (net.Conn, error) {
                return net.Dial("unix", p.socketPath)
            },
        },
    }

    resp, err := client.Post(url, "application/json", bytes.NewReader(data))
    // ... read the body, turn non-200 responses into CNI errors
    return body, nil
}
```

The command (`DEL`) travels in the request's environment map (`CNI_COMMAND`), built by `newCNIRequest`.

**Step 2.3**: CNI Server processes DEL request

```go
// go-controller/pkg/cni/cni.go
func (pr *PodRequest) cmdDel(clientset *ClientSet) (*Response, error) {
    // assume success case, return an empty Result
    response := &Response{}
    response.Result = &current.Result{}
    // ...
    pod, err := clientset.getPod(pr.PodNamespace, pr.PodName)
    // ... a pod that is already gone is not an error
    // ... DHCP lease release and SR-IOV/DPU specific handling

    podInterfaceInfo := &PodInterfaceInfo{
        IsDPUHostMode:  config.IsModeDPUHost(),
        IsSimulatedDPU: util.IsSimulatedDPU(),
        NetdevName:     netdevName,
    }
    if !config.UnprivilegedMode {
        err := podRequestInterfaceOps.UnconfigureInterface(pr, podInterfaceInfo, clientset.podLister, pod)
        if err != nil {
            return nil, err
        }
    }
    // ... in unprivileged mode the shim calls UnconfigureInterface itself
    return response, nil
}
```

`UnconfigureInterface` (`go-controller/pkg/cni/helper_linux.go`) does not read the pod annotation to find the port. The host interface name is derived from the sandbox ID (first 15 characters), or, for the primary interface when network segmentation is enabled, all OVS interfaces with `external-ids:sandbox=<sandbox ID>` are looked up and removed.

### Phase 3: OVS Port Removal

**Step 3.1**: CNI Server removes port from OVS br-int

`UnconfigureInterface` calls `PodRequest.deletePort` for each host interface, which runs `ovs-vsctl del-port br-int <iface>` (a missing port is not an error, DEL is idempotent). It then clears the pod's bandwidth (QoS) settings and flushes the pod's conntrack entries (`deletePodConntrack`).

```bash
# Remove veth from bridge
ovs-vsctl del-port br-int veth1a2b3c4d

# Verify removal
ovs-vsctl list-ports br-int | grep veth1a2b3c4d
# (no output - port removed)
```

**Step 3.2**: veth pair is deleted

After removing the OVS port, `deletePort` deletes the host-side link explicitly (`util.LinkDelete`), which destroys both ends of the veth pair. SR-IOV representor ports are only set down, not deleted. Anything left over disappears when the container runtime deletes the netns.

```bash
# Before deletion:
ip link show veth1a2b3c4d
10: veth1a2b3c4d@if9: <BROADCAST,MULTICAST,UP,LOWER_UP> ...

# After netns deletion:
ip link show veth1a2b3c4d
# Device "veth1a2b3c4d" does not exist
```

**Step 3.3**: CNI Server returns success

```bash
# CNI DEL returns empty result on success
# (No JSON output for DEL command)
```

### Phase 4: ovn-controller Detects Port Removal

**Step 4.1**: ovn-controller detects OVS port removal

```bash
# ovn-controller monitors OVS for port changes
# Detects veth1a2b3c4d removal from br-int
```

**Step 4.2**: ovn-controller unbinds port in SBDB

```bash
# ovn-controller updates SBDB Port_Binding
# Removes chassis assignment
```

**SBDB State After Unbind**:

```bash
(northd)$ ovn-sbctl list port_binding | grep default_nginx-pod -A20
_uuid               : efgh5678-90ab-cdef-1234-567890abcdef
chassis             : []                    # ← Chassis removed
datapath            : <node1-switch-datapath-uuid>
logical_port        : "default_nginx-pod"
mac                 : ["0a:58:0a:80:00:05 10.128.0.5"]
port_security       : ["0a:58:0a:80:00:05 10.128.0.5"]
up                  : false                 # ← Changed from true to false
```

**Step 4.3**: ovn-controller removes OpenFlow rules

```bash
# ovn-controller removes flows for this port
ovs-ofctl dump-flows br-int | grep 0a:58:0a:80:00:05
# (no output - flows removed)
```

### Phase 5: Zone Controller Watches Pod Deletion

**Step 5.1**: Zone controller receives Pod deletion event

The pod handler is the one started by `BaseNetworkController.WatchPods` (`go-controller/pkg/ovn/base_network_controller_pods.go`), through the retry framework. The delete path is taken when the Pod object is removed from the API server, and also when a pod reaches a completed phase (Succeeded/Failed) while the object still exists. For the default network it ends in `DefaultNetworkController.deleteLogicalPort`:

```go
// go-controller/pkg/ovn/pods.go
func (oc *DefaultNetworkController) deleteLogicalPort(pod *corev1.Pod, portInfo *lpInfo) (err error) {
    podDesc := pod.Namespace + "/" + pod.Name
    klog.Infof("Deleting pod: %s", podDesc)

    if pod.Spec.HostNetwork {
        return nil
    }

    pInfo, err := oc.deletePodLogicalPort(pod, portInfo, types.DefaultNetworkName)
    if err != nil {
        return err
    }
    // ... UDN open-port ACL cleanup; return if there was no port to delete (pInfo == nil)

    canCleanup, err := oc.canCleanupPodIPResources(pod, pInfo.logicalSwitch, pInfo.ips)
    // ... return if another pod now owns these IPs

    // ... delete per-pod GR SNAT (if DisableSNATMultipleGWs) and external gateway routes
    // ... skip release for live-migratable pods whose IPs are not managed by this zone

    // Keep IPs reserved until their networking is removed, so a new owner
    // cannot reuse them during teardown.
    return oc.releasePodIPs(pod, types.DefaultNetworkName, pInfo)
}
```

**Step 5.2**: Zone controller deletes Logical Switch Port from NBDB

`BaseNetworkController.deletePodLogicalPort` builds one NBDB transaction that removes the port from the namespace port group (`deletePodFromNamespace`) and deletes the LSP from the node switch (`delLSPOps`). It returns the port's switch and IPs so the caller can clean up IP-keyed state and release the addresses (Step 5.3).

```bash
# Equivalent OVN NBDB command (the zone controller uses libovsdb, not ovn-nbctl)
ovn-nbctl lsp-del default_nginx-pod

# Verify deletion
ovn-nbctl list logical_switch_port | grep default_nginx-pod
# (no output - LSP deleted)
```

**Step 5.3**: Zone controller releases IP/MAC from allocator

The release is the last step of `deleteLogicalPort`, after the LSP is gone, so the IP cannot be handed to a new pod while the old networking still exists:

```go
// go-controller/pkg/ovn/base_network_controller_pods.go
func (bnc *BaseNetworkController) releasePodIPs(pod *corev1.Pod, nadKey string, pInfo *lpInfo) error {
    if err := bnc.lsManager.ReleaseIPs(pInfo.logicalSwitch, bnc.podIPOwner(pod, nadKey), pInfo.ips); err != nil {
        return fmt.Errorf("cannot release IPs of port %s on switch %s: %w", pInfo.name, pInfo.logicalSwitch, err)
    }
    return nil
}
```

The release is owner-aware: `ReleaseIPs` only frees addresses that are still recorded for this pod. The MAC is derived from the IP, so there is no separate MAC allocator to update. After the release, 10.128.0.5 is available again and a later pod on the same node may reuse it.

### Phase 6: Container Runtime Cleanup

**Step 6.1**: Container runtime deletes network namespace

```bash
# Container runtime (e.g., CRI-O) removes netns
rm /var/run/netns/cni-1a2b3c4d

# Verify netns deletion
ip netns list | grep cni-1a2b3c4d
# (no output - netns deleted)
```

**Step 6.2**: Pod marked as terminated

```bash
kubectl get pod nginx-pod
# Error from server (NotFound): pods "nginx-pod" not found
```

---

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant K8s API Server
    participant Kubelet
    participant CNI Server
    participant OVS
    participant ovn-controller
    participant Zone Controller
    participant NBDB
    participant IP Allocator

    User->>K8s API Server: kubectl delete pod nginx-pod
    K8s API Server->>K8s API Server: Set deletionTimestamp
    K8s API Server->>Kubelet: Pod deletion event

    Kubelet->>Kubelet: Send SIGTERM to container
    Kubelet->>Kubelet: Wait for graceful shutdown
    Kubelet->>Kubelet: Send SIGKILL (if needed)

    Kubelet->>CNI Server: CNI DEL request
    CNI Server->>OVS: Remove port from br-int
    OVS-->>CNI Server: Port removed
    CNI Server-->>Kubelet: CNI DEL success

    ovn-controller->>OVS: Detect port removal
    ovn-controller->>SBDB: Unbind port (remove chassis)
    ovn-controller->>OVS: Remove OpenFlow rules

    Zone Controller->>K8s API Server: Watch Pod deletion
    Zone Controller->>NBDB: Delete LSP (default_nginx-pod)
    NBDB-->>Zone Controller: LSP deleted

    Zone Controller->>IP Allocator: Release IP (10.128.0.5)
    IP Allocator-->>Zone Controller: IP available for reuse

    Kubelet->>Kubelet: Delete network namespace
    Kubelet->>K8s API Server: Update Pod status (Terminated)
    K8s API Server->>K8s API Server: Remove Pod from etcd
```

---

## Timeline

**Typical Pod Deletion Timeline**:

| Time | Event | Component |
|------|-------|-----------|
| T+0ms | Pod deletion initiated | kubectl / User |
| T+50ms | deletionTimestamp set | K8s API Server |
| T+100ms | SIGTERM sent to container | Kubelet |
| T+30000ms | Graceful shutdown period | Container |
| T+30050ms | SIGKILL sent (if still running) | Kubelet |
| T+30100ms | CNI DEL request sent | Kubelet |
| T+30150ms | OVS port removed | CNI Server |
| T+30200ms | ovn-controller unbinds port | ovn-controller |
| T+30250ms | Zone controller deletes LSP | Zone Controller |
| T+30300ms | IP released to allocator | Zone Controller |
| T+30350ms | Network namespace deleted | Container Runtime |
| T+30400ms | Pod removed from etcd | K8s API Server |

**Total**: ~30.4s (30s graceful shutdown + 400ms cleanup)

**Note**: If pod exits immediately (e.g., completed job), total time ~400ms.

---

## Cleanup Verification

### Verify OVS Port Removed

```bash
# Check OVS bridge ports
ovs-vsctl list-ports br-int

# Should NOT include the deleted pod's veth
# veth1a2b3c4d should be gone
```

### Verify veth Pair Deleted

```bash
# List all veth pairs
ip link show type veth

# Should NOT include the deleted pod's veth
```

### Verify LSP Deleted from NBDB

```bash
# Check LSP in NBDB
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c northd -- \
  ovn-nbctl list logical_switch_port | grep default_nginx-pod

# Should return empty (LSP deleted)
```

### Verify IP Released

```bash
# Create new pod, should be able to get same IP
kubectl run test-pod --image=nginx

# Check if IP was reused
kubectl get pod test-pod -o wide
# IP may be 10.128.0.5 (the released IP)
```

### Verify Port Binding Removed from SBDB

```bash
# Check SBDB port bindings
kubectl exec -n ovn-kubernetes ovnkube-node-<node> -c northd -- \
  ovn-sbctl list port_binding | grep default_nginx-pod

# Should return empty or show up=false with no chassis
```

---

## Graceful vs Forced Deletion

### Graceful Deletion (Default)

```bash
# Normal deletion with 30s grace period
kubectl delete pod nginx-pod

# Pod has time to shut down cleanly
# terminationGracePeriodSeconds: 30 (default)
```

**Timeline**:
1. deletionTimestamp set
2. SIGTERM sent to container
3. Wait up to 30 seconds
4. SIGKILL if still running
5. Network cleanup

### Forced Deletion

```bash
# Immediate deletion (0s grace period)
kubectl delete pod nginx-pod --grace-period=0 --force

# WARNING: Container is SIGKILL'd immediately
```

**Timeline**:
1. deletionTimestamp set
2. SIGKILL sent immediately (no SIGTERM)
3. Network cleanup

**Use Cases for Forced Deletion**:
- Pod stuck in Terminating state
- Node failure (pod can't be gracefully terminated)
- Emergency cleanup

---

## Handling Stuck Deletions

### Issue: Pod Stuck in Terminating

**Symptom**:

```bash
kubectl get pod nginx-pod
NAME        READY   STATUS        RESTARTS   AGE
nginx-pod   1/1     Terminating   0          5m
```

**Causes**:
1. Finalizers preventing deletion
2. CNI DEL hung
3. Node failure (pod on unreachable node)

**Debug**:

```bash
# Check for finalizers
kubectl get pod nginx-pod -o yaml | grep finalizers -A5

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server

# Check if node is ready
kubectl get node <node>
```

**Fix 1: Remove Finalizers**

```bash
# Edit pod and remove finalizers
kubectl patch pod nginx-pod -p '{"metadata":{"finalizers":null}}'
```

**Fix 2: Force Delete**

```bash
# Force delete (last resort)
kubectl delete pod nginx-pod --grace-period=0 --force
```

**Fix 3: Node Failure - Delete from etcd**

```bash
# If node is gone, manually remove pod
kubectl delete pod nginx-pod --grace-period=0 --force
```

---

## Cleanup Best Practices

### 1. Allow Graceful Shutdown

```yaml
# ✅ Good: Specify appropriate grace period
spec:
  terminationGracePeriodSeconds: 30  # Default
  containers:
  - name: app
    lifecycle:
      preStop:
        exec:
          command: ["/bin/sh", "-c", "sleep 5; /app/shutdown"]
```

### 2. Handle SIGTERM Properly

```go
// ✅ Good: Application handles SIGTERM
func main() {
    sigChan := make(chan os.Signal, 1)
    signal.Notify(sigChan, syscall.SIGTERM)

    <-sigChan
    log.Println("Received SIGTERM, shutting down...")

    // Graceful shutdown logic
    server.Shutdown(context.Background())
}
```

### 3. Monitor Deletion Time

```bash
# ✅ Good: Alert if pods take >60s to delete
kubectl get events --sort-by='.lastTimestamp' | grep Killing

# Monitor deletion duration
```

---

## Common Issues

### Issue 1: OVS Port Not Removed

**Symptom**: veth still attached to br-int after deletion

**Cause**: CNI DEL failed or CNI server not responding

**Debug**:
```bash
# Check OVS ports
ovs-vsctl list-ports br-int

# Check CNI server logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c cni-server
```

**Fix**: Manually remove port:
```bash
ovs-vsctl del-port br-int <veth>
```

### Issue 2: LSP Not Deleted from NBDB

**Symptom**: LSP still in NBDB after pod deletion

**Cause**: Zone controller not watching pods or NBDB connection issue

**Debug**:
```bash
# Check LSP in NBDB
ovn-nbctl list logical_switch_port | grep <pod-name>

# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller
```

**Fix**: Manually delete LSP:
```bash
ovn-nbctl lsp-del <lsp-name>
```

### Issue 3: IP Not Released

**Symptom**: IP marked as allocated but pod deleted

**Cause**: Zone controller crashed during cleanup or IP allocator desync

**Debug**:
```bash
# Try creating new pod, see if IP conflict
kubectl run test-pod --image=nginx
kubectl get pod test-pod -o wide

# Check zone controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<node> -c ovnkube-controller
```

**Fix**: Restart zone controller to resync IP allocator state.

---

## Orphaned Resource Cleanup

### Detect Orphaned LSPs

```bash
# List all LSPs
ovn-nbctl list logical_switch_port

# Compare to running pods
kubectl get pods --all-namespaces -o wide

# Find LSPs without corresponding pods (orphaned)
```

### Cleanup Script

```bash
#!/bin/bash
# cleanup-orphaned-lsps.sh

# Get all LSPs with pod names
LSPs=$(ovn-nbctl --format=json list logical_switch_port | \
  jq -r '.data[] | select(.[2][1]["k8s.ovn.org/pod-name"]) | .[1][1]')

# Get all running pods
PODS=$(kubectl get pods --all-namespaces -o json | \
  jq -r '.items[].metadata.name')

# Find orphaned LSPs
for lsp in $LSPs; do
  pod_name=$(echo $lsp | sed 's/default_//')
  if ! echo "$PODS" | grep -q "^${pod_name}$"; then
    echo "Orphaned LSP: $lsp"
    # ovn-nbctl lsp-del $lsp  # Uncomment to delete
  fi
done
```

---

## See Also

- [Pod Creation Workflow](pod-creation.md) - Pod creation flow
- [Network Attachment](network-attachment.md) - veth and netns setup
- [IPAM Flow](ipam-flow.md) - IP allocation and release

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-17 | Documentation Team | Initial pod deletion workflow (Phase 4, Week 17) |

<!-- code-validated: d1130b92a 2026-12-01 -->
