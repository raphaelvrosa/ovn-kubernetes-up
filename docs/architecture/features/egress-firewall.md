# Egress Firewall

## Overview

**EgressFirewall** in OVN-Kubernetes provides **namespace-level egress filtering** for traffic leaving the cluster to external destinations. It functions as an outbound firewall, allowing administrators to control which external IPs, domains, and ports pods can access.

**Key Features:**
- **Namespace-Scoped**: One EgressFirewall per namespace
- **External Traffic Filtering**: Controls pod → external IP/domain communication
- **Allow/Deny Rules**: Explicit allow or deny for egress traffic
- **Domain Name Support**: Filter by FQDN (e.g., `api.github.com`)
- **CIDR Block Support**: Filter by IP range (e.g., `10.0.0.0/8`)
- **Port-Level Filtering**: Control access by TCP/UDP port

**Difference from NetworkPolicy:**
- **NetworkPolicy**: Controls pod-to-pod and pod-to-service (internal cluster traffic)
- **EgressFirewall**: Controls pod-to-external (traffic leaving cluster)

---

## Architecture

### Components Involved

| Component | Role | Location |
|-----------|------|----------|
| **EgressFirewall Controller** | Watches EgressFirewall CRD, creates OVN ACLs | ovnkube-controller (per-node) |
| **DNS Name Resolver Controller** | Resolves FQDNs to IPs, updates Address_Sets | ovnkube-cluster-manager |
| **Address Set Manager** | Manages IP sets for CIDR and domain rules | ovnkube-controller |
| **OVN ACLs** | Firewall rules on logical routers (egress point) | NBDB (per-node) |
| **ovn-controller** | Translates ACLs to OpenFlow rules | Every node |
| **OVS** | Enforces OpenFlow rules at gateway router | Every node (br-int) |

### High-Level Flow

**EgressFirewall Creation:**
1. **User creates** EgressFirewall CRD via `kubectl apply`
2. **Kubernetes API** stores EgressFirewall in etcd
3. **EgressFirewall Controller** (per-node) watches for EgressFirewall events
4. **Controller** converts rules to OVN ACLs:
   - **CIDR rules**: Create ACL with IP match (e.g., `ip4.dst == 10.0.0.0/8`)
   - **Domain rules**: Create Address_Set, DNS resolver updates IPs
   - Apply ACLs to **Gateway Router** (egress point)
5. **OVN NBDB** stores ACLs on Gateway Router
6. **ovn-northd** translates ACLs to logical flows (SBDB)
7. **ovn-controller** programs OpenFlow rules in br-int
8. **OVS** enforces rules on pod egress traffic (before SNAT)

**Packet Enforcement:**
- **Evaluation Point**: At Gateway Router (after pod routing, before SNAT to external)
- **Direction**: `from-lport` (egress from cluster)
- **Action**: `allow-related` or `drop`

---

## EgressFirewall CRD

### Syntax

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default  # Must be named "default"
  namespace: production
spec:
  egress:
  - type: Allow
    to:
      cidrSelector: 192.168.0.0/16
  - type: Deny
    to:
      dnsName: "*.facebook.com"
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0  # Allow all other traffic
```

**Rules:**
- **Evaluated in order** (first match wins)
- **Default behavior**: If no rule matches, traffic is **allowed** (explicit allow-all at end recommended)
- **One per namespace**: Only one EgressFirewall named "default" per namespace

---

### Rule Types

#### 1. CIDR Selector (IP Range)

**Allow or deny traffic to IP ranges:**

```yaml
egress:
- type: Deny
  to:
    cidrSelector: 10.0.0.0/8  # Deny RFC1918 private network
```

**Example Use Cases:**
- Block access to private IPs (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16)
- Allow only specific external IPs (customer VPN gateway)
- Deny access to cloud metadata services (169.254.169.254/32)

#### 2. DNS Name Selector (Domain)

**Allow or deny traffic to FQDNs:**

```yaml
egress:
- type: Allow
  to:
    dnsName: api.github.com
- type: Deny
  to:
    dnsName: "*.facebook.com"  # Wildcard supported
```

**How it works:**
1. **DNS Name Resolver Controller** (cluster-manager) periodically resolves FQDN
2. **Resolved IPs** stored in Address_Set (e.g., `as_egfw_github_v4`)
3. **ACL matches** on `ip4.dst == $as_egfw_github_v4`
4. **Updates**: DNS re-resolved every 5 minutes, Address_Set updated

**Example Use Cases:**
- Allow access to external APIs (github.com, api.stripe.com)
- Deny social media sites (*.facebook.com, *.twitter.com)
- Allow specific SaaS endpoints (*.salesforce.com)

**Limitations:**
- DNS resolution happens periodically (5-minute interval) - IP changes may have delay
- Does not inspect SNI (Server Name Indication) - matches resolved IPs only
- Does not decrypt HTTPS - cannot filter by URL path

#### 3. Port-Level Filtering

**Allow or deny traffic to specific TCP/UDP ports:**

```yaml
egress:
- type: Allow
  to:
    cidrSelector: 0.0.0.0/0
  ports:
  - protocol: TCP
    port: 443  # Allow HTTPS
  - protocol: TCP
    port: 80   # Allow HTTP
  - protocol: UDP
    port: 53   # Allow DNS
- type: Deny
  to:
    cidrSelector: 0.0.0.0/0  # Deny all other ports
```

**Example Use Cases:**
- Allow only HTTPS egress (block HTTP, SSH, etc.)
- Allow DNS queries only to specific resolvers
- Block outbound SSH (port 22) to prevent data exfiltration

---

## OVN ACL Implementation

### Enforcement Point

EgressFirewall ACLs are applied to the **Gateway Router**, not the node-local-switch:

**Why?**
- **After pod routing**: Packet has already been routed from pod to gateway
- **Before SNAT**: ACL sees real pod IP as source (not node IP)
- **Single enforcement point**: All egress traffic funnels through gateway router

**Gateway Router**:
- Shared gateway mode: `GR-<hostname>` (per-node gateway router)
- Local gateway mode: Same, dedicated gateway router

### ACL Structure

**Example: Deny 10.0.0.0/8**

```text
ACL on Gateway Router "GR-fedora-0"
  Direction: from-lport (egress)
  Priority: 1000
  Match: ip4.dst == 10.0.0.0/8 && inport == "rtoj-GR-fedora-0"
  Action: drop
  Log: false
```

**Match Explanation:**
- `ip4.dst == 10.0.0.0/8`: Destination is in 10.0.0.0/8 range
- `inport == "rtoj-GR-fedora-0"`: Traffic entering gateway router from cluster
- **Action**: Drop packet (silent drop, no ICMP unreachable)

**Example: Allow api.github.com**

```text
Address_Set: "as_egfw_production_github_v4"
  Addresses: ["140.82.121.6", "140.82.121.5"]  # Resolved from api.github.com

ACL on Gateway Router "GR-fedora-0"
  Direction: from-lport (egress)
  Priority: 1100  # Higher than deny rules
  Match: ip4.dst == $as_egfw_production_github_v4 && inport == "rtoj-GR-fedora-0"
  Action: allow-related
```

**Match Explanation:**
- `ip4.dst == $as_egfw_production_github_v4`: Destination is one of GitHub's IPs
- **Action**: Allow and track connection state (allow-related)

### Priority Model

EgressFirewall uses a **first-match-wins** priority model:

| Priority | Rule Type | Example |
|----------|-----------|---------|
| **2000+** | Reserved for system | DNS to kube-dns (always allowed) |
| **1100-1999** | **Allow rules** | Allow api.github.com, allow 192.168.0.0/16 |
| **1000-1099** | **Deny rules** | Deny *.facebook.com, deny 10.0.0.0/8 |
| **900-999** | **Default allow** (implicit) | Allow all other traffic |

**Important**: Rules in EgressFirewall CRD are evaluated **in order**. First matching rule determines action.

**Example:**

```yaml
egress:
- type: Allow     # Priority 1100
  to:
    cidrSelector: 192.168.1.100/32
- type: Deny      # Priority 1000
  to:
    cidrSelector: 192.168.0.0/16
- type: Allow     # Priority 900 (default allow)
  to:
    cidrSelector: 0.0.0.0/0
```

**Result:**
- Traffic to `192.168.1.100` → Allowed (rule 1, priority 1100)
- Traffic to `192.168.1.50` → Denied (rule 2, priority 1000)
- Traffic to `8.8.8.8` → Allowed (rule 3, priority 900)

---

## DNS Name Resolution

### Resolution Process

**When EgressFirewall has `dnsName: api.github.com`:**

1. **DNS Name Resolver Controller** (cluster-manager) starts periodic resolution
2. **DNS query** sent to cluster DNS (kube-dns / CoreDNS)
3. **Response received**: `[140.82.121.6, 140.82.121.5]`
4. **Address_Set created/updated**:
   ```
   Name: "as_egfw_production_github_v4"
   Addresses: ["140.82.121.6", "140.82.121.5"]
   ```
5. **ACL references Address_Set**: `ip4.dst == $as_egfw_production_github_v4`

**Re-resolution:**
- **Interval**: Every 5 minutes
- **TTL-based** (if DNS TTL < 5 min, use TTL)
- **Updates Address_Set** if IPs change

### Wildcard Domains

**Syntax**: `*.example.com` (matches all subdomains)

**How it works:**
- **Pattern matching** on DNS response (A/AAAA records)
- **Example**: `dnsName: "*.facebook.com"` matches:
  - `www.facebook.com` → `157.240.241.35`
  - `api.facebook.com` → `157.240.241.36`
  - `graph.facebook.com` → `157.240.241.37`
- **All resolved IPs** added to Address_Set

**Limitations:**
- Does **not** match apex domain (`facebook.com` != `*.facebook.com`)
- To block both, use two rules:
  ```yaml
  - type: Deny
    to:
      dnsName: facebook.com
  - type: Deny
    to:
      dnsName: "*.facebook.com"
  ```

### IPv6 Support

**Dual-stack resolution:**

```yaml
egress:
- type: Allow
  to:
    dnsName: api.github.com
```

**Resulting Address_Sets:**
- `as_egfw_production_github_v4`: IPv4 addresses (`140.82.121.6`, ...)
- `as_egfw_production_github_v6`: IPv6 addresses (`2606:50c0:8000::154`, ...)

**ACLs created:**
- IPv4 ACL: `ip4.dst == $as_egfw_production_github_v4`
- IPv6 ACL: `ip6.dst == $as_egfw_production_github_v6`

---

## EgressFirewall Examples

### Example 1: Block RFC1918 Private Networks

**Use Case**: Prevent pods from accessing internal infrastructure.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: production
spec:
  egress:
  - type: Deny
    to:
      cidrSelector: 10.0.0.0/8
  - type: Deny
    to:
      cidrSelector: 172.16.0.0/12
  - type: Deny
    to:
      cidrSelector: 192.168.0.0/16
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0  # Allow all other (internet)
```

**Effect**: Pods can access internet but not internal networks.

---

### Example 2: Allow Only Specific External APIs

**Use Case**: Restrict egress to approved SaaS providers.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: production
spec:
  egress:
  - type: Allow
    to:
      dnsName: api.github.com
  - type: Allow
    to:
      dnsName: api.stripe.com
  - type: Allow
    to:
      dnsName: "*.amazonaws.com"  # Allow AWS services
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0     # Allow DNS (UDP 53)
    ports:
    - protocol: UDP
      port: 53
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0     # Deny all other traffic
```

**Effect**: Pods can only access GitHub, Stripe, and AWS. All other egress is blocked.

**Important**: Always allow DNS (port 53) when using domain-based rules.

---

### Example 3: Block Social Media and File Sharing

**Use Case**: Prevent data exfiltration via public services.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: production
spec:
  egress:
  - type: Deny
    to:
      dnsName: "*.facebook.com"
  - type: Deny
    to:
      dnsName: "*.twitter.com"
  - type: Deny
    to:
      dnsName: "*.dropbox.com"
  - type: Deny
    to:
      dnsName: "*.drive.google.com"
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0  # Allow all other
```

**Effect**: Blocks access to social media and file sharing, allows everything else.

---

### Example 4: HTTPS-Only Egress

**Use Case**: Enforce encrypted connections, block plain HTTP.

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressFirewall
metadata:
  name: default
  namespace: production
spec:
  egress:
  - type: Allow
    to:
      cidrSelector: 0.0.0.0/0
    ports:
    - protocol: TCP
      port: 443  # HTTPS
    - protocol: UDP
      port: 53   # DNS
  - type: Deny
    to:
      cidrSelector: 0.0.0.0/0  # Deny all other (including HTTP/80)
```

**Effect**: Pods can only egress via HTTPS (443) and DNS (53). HTTP (80) is blocked.

---

## Integration with Other Features

### EgressFirewall + EgressIP

**Scenario**: Namespace has both EgressFirewall (filtering) and EgressIP (SNAT).

**Question**: Which happens first?

**Answer**: **EgressFirewall first, then EgressIP SNAT**

**Packet Flow:**

```text
Pod (10.244.1.5, namespace=production)
  ↓ Send to 8.8.8.8:53
OVN Logical Router (routing to gateway)
  ↓
EgressFirewall ACL Check (on Gateway Router)
  ↓ Match: Allow 0.0.0.0/0:53 → allow-related
  ↓ (If denied, packet dropped here)
EgressIP Reroute
  ↓ Reroute to node with EgressIP 172.18.0.100
Gateway Router SNAT
  ↓ SNAT: 10.244.1.5 → 172.18.0.100
External Network
  ↓ Packet arrives: src=172.18.0.100, dst=8.8.8.8
```

**Key Point**: EgressFirewall sees **pod IP** as source (before SNAT), so it filters based on pod identity, not EgressIP.

---

### EgressFirewall + NetworkPolicy

**Scenario**: Namespace has both EgressFirewall and NetworkPolicy with egress rules.

**Question**: Do both apply?

**Answer**: **Yes, both are enforced (AND logic)**

**Packet Flow:**

```text
Pod (10.244.1.5)
  ↓ Send to 8.8.8.8:53
NetworkPolicy Egress ACL (on node-local-switch)
  ↓ Check: Is egress to 8.8.8.8:53 allowed by NetworkPolicy?
  ↓ If denied → DROP (never reaches EgressFirewall)
  ↓ If allowed → Continue
OVN Logical Router (routing)
  ↓
EgressFirewall ACL (on Gateway Router)
  ↓ Check: Is egress to 8.8.8.8:53 allowed by EgressFirewall?
  ↓ If denied → DROP
  ↓ If allowed → Continue
SNAT (Gateway Router)
  ↓ SNAT to node IP or EgressIP
External Network
```

**Key Point**: Traffic must pass **both** NetworkPolicy (pod → external) **and** EgressFirewall (gateway → external).

**Best Practice**: Use EgressFirewall for external destinations, NetworkPolicy for pod-to-pod.

---

## Performance Characteristics

### DNS Resolution Overhead

**For domain-based rules:**
- **Resolution interval**: 5 minutes (default)
- **DNS query overhead**: ~10-50 ms per FQDN
- **Address_Set update**: < 1 ms (OVN in-place update)

**Scaling:**
- **FQDNs per EgressFirewall**: 10-100 recommended
- **Total Address_Set updates**: < 100/min across cluster

**Optimization**: Cache DNS responses to reduce resolver load.

---

### ACL Evaluation Overhead

**Per-Packet Cost:**
- **No EgressFirewall**: ~1-2 µs (no ACL evaluation at gateway)
- **With EgressFirewall**: ~5-10 µs (ACL lookup + conntrack)

**Impact**: Minimal for most workloads. High packet-rate egress (>100K pps) may see 5-10% CPU increase.

---

## Troubleshooting

### Egress Traffic Being Blocked

**Symptoms:**
- Connection timeout to external IPs
- `curl` returns "connection timed out"

**Diagnosis:**

```bash
# 1. Check if EgressFirewall exists in namespace
kubectl get egressfirewall -n <namespace>

# 2. Check EgressFirewall rules
kubectl get egressfirewall default -n <namespace> -o yaml

# 3. Check OVN ACLs on Gateway Router
GR_NAME=$(ovn-nbctl lr-list | grep GR | awk '{print $1}')
ovn-nbctl list ACL | grep -A10 $GR_NAME

# 4. Check if destination IP matches deny rule
# Example: Trying to reach 10.0.0.50, check if 10.0.0.0/8 is denied
ovn-nbctl list ACL | grep "ip4.dst == 10.0.0.0/8"

# 5. For domain rules, check Address_Set
ovn-nbctl list Address_Set | grep -A5 egfw

# 6. Test with ovn-trace (from pod to external IP)
ovn-trace --detailed <gateway-router> \
  'inport == "rtoj-GR-<hostname>" && \
   ip4.src == <pod-ip> && ip4.dst == <external-ip>'

# Look for ACL drop in output
```

**Common Causes:**
- **Deny rule too broad**: Deny 0.0.0.0/0 blocks everything
- **Missing allow-all at end**: Default behavior is allow, but if last rule is deny, some traffic may be blocked
- **Domain not resolved**: DNS failure → Address_Set empty → traffic dropped

---

### Domain-Based Rule Not Working

**Symptoms:**
- Allowed domain (e.g., `api.github.com`) is blocked
- Packet reaches destination IP but doesn't match ACL

**Diagnosis:**

```bash
# 1. Check DNS resolution succeeded
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<id> | grep "DNS resolution"

# 2. Check Address_Set has IPs
ovn-nbctl list Address_Set | grep -A10 "egfw.*github"

# Should show:
# name: "as_egfw_production_github_v4"
# addresses: ["140.82.121.6", ...]

# 3. Manually resolve domain
nslookup api.github.com

# 4. Check if resolved IP is in Address_Set
RESOLVED_IP=140.82.121.6
ovn-nbctl list Address_Set | grep $RESOLVED_IP

# 5. Check ACL references Address_Set
ovn-nbctl list ACL | grep "as_egfw.*github"
```

**Common Causes:**
- **DNS resolution failed**: Check cluster DNS (kube-dns / CoreDNS) is working
- **IP changed**: GitHub uses CDN, IPs may change - wait 5 min for re-resolution
- **Wildcard mismatch**: `*.github.com` does NOT match `github.com` (apex domain)

---

### EgressFirewall Not Enforced

**Symptoms:**
- Created EgressFirewall but traffic still flows (expected to be blocked)

**Diagnosis:**

```bash
# 1. Check EgressFirewall was created
kubectl get egressfirewall -n <namespace>

# 2. Check EgressFirewall Controller logs
kubectl logs -n ovn-kubernetes ovnkube-node-<id> -c ovnkube-controller | grep EgressFirewall

# 3. Verify ACLs were created on Gateway Router
GR_NAME=$(ovn-nbctl lr-list | grep GR | awk '{print $1}')
ovn-nbctl find ACL external_ids:EgressFirewall=default_<namespace>

# 4. Check ovn-controller is running
kubectl get pods -n ovn-kubernetes | grep ovnkube-node
```

**Common Causes:**
- **Not named "default"**: EgressFirewall must be named `default` (hardcoded requirement)
- **Controller not running**: ovnkube-controller crashed or not started
- **Rules evaluated in wrong order**: First rule is "Allow 0.0.0.0/0" → all traffic allowed

---

## Limitations

### 1. No Deep Packet Inspection

**EgressFirewall cannot:**
- Inspect HTTPS SNI (Server Name Indication) - only resolves DNS
- Filter by URL path (`https://api.github.com/repos` vs `/users`)
- Decrypt TLS traffic

**Workaround**: Use external proxy (Squid, Envoy) with SSL interception for URL-level filtering.

---

### 2. DNS-Based Rules Have Lag

**DNS resolution happens periodically (5 min interval):**
- IP changes may not be detected immediately
- CDN IP rotation can cause intermittent failures

**Workaround**: Use CIDR rules for critical destinations if IP range is stable.

---

### 3. One EgressFirewall Per Namespace

**Cannot have multiple EgressFirewall CRDs in same namespace**:

```bash
# This will fail
kubectl apply -f egress-firewall-prod.yaml   # name: prod-egress
kubectl apply -f egress-firewall-dev.yaml    # name: dev-egress (ERROR: only "default" allowed)
```

**Workaround**: Put all rules in single EgressFirewall named `default`.

---

### 4. No Per-Pod Filtering

**EgressFirewall applies to entire namespace**, not individual pods.

**Workaround**: Use separate namespaces for pods with different egress requirements.

---

## Best Practices

### 1. Always Include Default Allow or Deny

**Explicit final rule prevents ambiguity:**

```yaml
egress:
# ... specific rules ...
- type: Allow
  to:
    cidrSelector: 0.0.0.0/0  # Explicit: allow all other traffic
```

or

```yaml
egress:
# ... specific allow rules ...
- type: Deny
  to:
    cidrSelector: 0.0.0.0/0  # Explicit: deny all other traffic (zero-trust)
```

### 2. Always Allow DNS

**If using domain-based rules or restrictive port filtering:**

```yaml
egress:
- type: Allow
  to:
    cidrSelector: 0.0.0.0/0
  ports:
  - protocol: UDP
    port: 53  # DNS
  - protocol: TCP
    port: 53  # DNS over TCP (rare but needed)
```

### 3. Test in Staging First

**EgressFirewall can break external integrations** (APIs, databases, SaaS).

Always:
1. Apply EgressFirewall to staging namespace
2. Test all external connections (APIs, webhooks, etc.)
3. Monitor logs for denied traffic
4. Only then apply to production

### 4. Use CIDR for Stable IPs, DNS for Dynamic IPs

**CIDR rules** are better for:
- Internal infrastructure (VPN gateways, databases)
- Cloud provider IP ranges (AWS S3, GCP services)

**DNS rules** are better for:
- Public SaaS APIs (GitHub, Stripe, Salesforce)
- CDNs (CloudFlare, Fastly)
- Wildcard domain blocks (*.facebook.com)

### 5. Monitor DNS Resolution

**Check DNS resolution is working:**

```bash
# Check DNS Name Resolver logs
kubectl logs -n ovn-kubernetes ovnkube-control-plane-<id> | grep "DNS resolution"

# Check Address_Set updates
ovn-nbctl list Address_Set | grep egfw

# Verify IPs are correct (compare with manual nslookup)
nslookup api.github.com
ovn-nbctl list Address_Set | grep -A5 github
```

---

## Related Documentation

- **[Network Policies](network-policies.md)** - Pod-to-pod and pod-to-service traffic filtering
- **[EgressIP](../../api-reference/egress-ip-api-spec.md)** - Predictable source IP for egress traffic
- **[Admin Network Policy](../../features/network-security-controls/admin-network-policy.md)** - Cluster-wide network policies

---

## Summary

OVN-Kubernetes EgressFirewall provides:

✅ **Namespace-Level Egress Filtering** - Control traffic to external destinations  
✅ **Domain-Based Rules** - Filter by FQDN (e.g., `api.github.com`)  
✅ **CIDR-Based Rules** - Filter by IP range (e.g., `10.0.0.0/8`)  
✅ **Port-Level Filtering** - Control by TCP/UDP port  
✅ **First-Match-Wins** - Rules evaluated in order, first match determines action  
✅ **Dynamic DNS Resolution** - Periodic re-resolution (5 min) for domain rules  

**Key Technologies:**
- **OVN ACLs**: Firewall rules on Gateway Routers (egress point)
- **Address_Sets**: Store resolved IPs for domain-based rules
- **DNS Name Resolver**: Periodic FQDN → IP resolution

**Enforcement:**
- **Point**: Gateway Router (after routing, before SNAT)
- **Sees**: Pod IP as source (not EgressIP or node IP)
- **Direction**: `from-lport` (egress from cluster)

**Use Cases:**
- Block RFC1918 private networks
- Allow only approved external APIs
- Block social media and file sharing
- Enforce HTTPS-only egress

For implementation details, see [EgressFirewall Controller documentation](../../controllers/ovn-controller/egressfirewall-controller.md) and [EgressFirewall API Specification](../../api-reference/egress-firewall-api-spec.md).

<!-- code-validated: d1130b92a 2026-12-01 -->
