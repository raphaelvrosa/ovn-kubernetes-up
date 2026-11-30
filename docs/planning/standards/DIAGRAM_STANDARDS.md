# Diagram Standards

> **Last Updated**: 2026-04-16
> **Status**: Active
> **Applies To**: All architecture and technical diagrams in OVN-Kubernetes documentation

---

## ⚠️ Architecture Requirement

**ALL diagrams MUST use Interconnect Mode ONLY.**

Central Mode is **DEPRECATED** and will be removed. See [ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md).

---

## Diagram Tool: Mermaid

**Tool**: [Mermaid](https://mermaid.js.org/)
**Version**: 10.4.0 (via mkdocs-mermaid2-plugin)
**Rendering**: Client-side JavaScript in browser

### Why Mermaid?

✅ **Pros**:
- Text-based (version control friendly)
- Renders in GitHub, GitLab, MkDocs
- No external tools required (PlantUML requires Java)
- Fast rendering
- Good support for flowcharts, sequence diagrams, graphs

❌ **Cons**:
- Native C4 diagram syntax has poor support (use graph diagrams instead)
- Limited layout control compared to visual tools

### Installation

Already configured in `mkdocs.yml`:
```yaml
plugins:
  - mermaid2:
      version: 10.4.0
```

No additional setup required.

---

## C4 Model Overview

We use the **C4 model** for architecture visualization:

```
C1: Context    → System in its environment (external users, systems)
C2: Container  → Major components (processes, databases, services)
C3: Component  → Internal structure of containers (classes, modules)
C4: Code       → Detailed code-level interactions (methods, functions)
```

**C4 Documentation Structure**:
```
docs/architecture/c4/
├── context.md              # C1: System Context
├── container.md            # C2: Container breakdown
├── components/             # C3: Component diagrams
│   ├── cluster-manager.md
│   ├── ovn-controller.md
│   └── node.md
└── code/                   # C4: Code-level diagrams
    ├── service-load-balancing.md
    └── egressip-allocation.md
```

---

## Diagram Types

### 1. Graph Diagrams (C1, C2, C3)

**Use For**: Architecture diagrams, component relationships, data flows

**Syntax**: `graph TB` (top-to-bottom), `graph LR` (left-to-right)

**Example**:
````markdown
```mermaid
graph TB
    subgraph "Kubernetes Cluster"
        K8s[Kubernetes API]
        Pod[Pod]
    end

    subgraph "OVN-Kubernetes"
        Controller[ovnkube-controller]
        NBDB[(Local NBDB<br/>Standalone)]
    end

    K8s -.->|Watch| Controller
    Controller -->|Write| NBDB

    classDef ovnk fill:#4A90E2,stroke:#2E5C8A,stroke-width:3px,color:#fff
    classDef k8s fill:#326CE5,stroke:#1A4D8F,stroke-width:2px,color:#fff

    class Controller,NBDB ovnk
    class K8s,Pod k8s
```
````

**Best Practices**:
- Use subgraphs for logical grouping
- Use solid arrows (`-->`) for control flow
- Use dashed arrows (`-.->`) for watch/observe relationships
- Use thick arrows (`==>`) for data flow
- Add labels to arrows for clarity
- Use CSS classes for consistent styling

---

### 2. Sequence Diagrams (C4, Flows)

**Use For**: Time-ordered interactions, API calls, flows

**Syntax**: `sequenceDiagram`

**Example**:
````markdown
```mermaid
sequenceDiagram
    participant User as kubectl
    participant API as Kubernetes API
    participant Ctrl as ovnkube-controller
    participant NBDB as Local NBDB

    User->>API: kubectl create pod
    API->>Ctrl: Pod ADDED event
    Ctrl->>Ctrl: Allocate IP
    Ctrl->>NBDB: Create Logical_Switch_Port
    NBDB-->>Ctrl: LSP created
    Ctrl->>API: Update Pod status
```
````

**Best Practices**:
- Use descriptive participant names (short labels + full names)
- Use `-->>` for return/response arrows
- Add `Note` boxes for important context
- Group related operations with `alt`/`opt`/`loop` blocks
- Keep sequences focused (< 15 interactions)

---

### 3. Class Diagrams (Code Documentation)

**Use For**: Data structures, object relationships

**Syntax**: `classDiagram`

**Example**:
````markdown
```mermaid
classDiagram
    class EgressIPController {
        +client clientset.Interface
        +egressIPLister Lister
        +queue WorkQueue
        +Start(ctx)
        +syncEgressIP(key) error
    }

    class EgressIP {
        +Spec EgressIPSpec
        +Status EgressIPStatus
    }

    EgressIPController --> EgressIP : watches
```
````

**Best Practices**:
- Use `+` for public, `-` for private, `#` for protected
- Show only relevant fields/methods
- Use relationships: `-->` (association), `--|>` (inheritance), `--*` (composition)

---

## Styling Guidelines

### Color Palette

Use consistent colors across all diagrams:

| Component Type | Fill Color | Stroke Color | Use For |
|----------------|------------|--------------|---------|
| **OVN-Kubernetes** | `#4A90E2` | `#2E5C8A` | ovnkube-controller, cluster-manager |
| **OVN Infrastructure** | `#E8F8F5` | `#27AE60` | NBDB, SBDB, northd, ovn-controller |
| **Kubernetes** | `#326CE5` | `#1A4D8F` | API Server, etcd, Kubelet |
| **Users/Actors** | `#27AE60` | `#1E8449` | Cluster Admin, App Developer |
| **External Systems** | `#95A5A6` | `#7F8C8D` | Cloud APIs, External Networks |
| **Data Plane** | `#FADBD8` | `#E74C3C` | OVS, Physical NIC |
| **Warning/Deprecated** | `#E74C3C` | `#C0392B` | Deprecated components |

### Defining Styles

**Method 1: Inline Style**:
```mermaid
graph TB
    Controller[ovnkube-controller]
    style Controller fill:#4A90E2,stroke:#2E5C8A,stroke-width:3px,color:#fff
```

**Method 2: CSS Classes** (Recommended):
```mermaid
graph TB
    Controller[ovnkube-controller]
    NBDB[(Local NBDB)]

    classDef ovnk fill:#4A90E2,stroke:#2E5C8A,stroke-width:3px,color:#fff
    classDef ovndb fill:#E8F8F5,stroke:#27AE60,stroke-width:3px,color:#000

    class Controller ovnk
    class NBDB ovndb
```

**Use CSS classes** for consistency across multiple nodes.

---

### Typography

**Node Labels**:
- **Primary label**: Component name (e.g., `ovnkube-controller`)
- **Secondary label**: Role/description (e.g., `Zone Controller`)
- **Tertiary label**: Details (e.g., `10+ controllers`)

**Format**:
```
NodeName[Primary Label<br/>Secondary Label<br/>Tertiary details]
```

**Example**:
```mermaid
graph TB
    Controller[ovnkube-controller<br/>⚙️ Zone Controller<br/>20+ components]
```

**Icons** (use sparingly):
- 🎯 Coordination
- 🖥️ Node
- 💾 Database
- 🔀 Switch
- 🌐 Network
- 📊 Metrics
- 🔒 Security
- ⚡ Performance

---

### Arrow Types

| Arrow | Syntax | Use For |
|-------|--------|---------|
| **Solid** | `-->` | Control flow, direct dependency |
| **Dashed** | `-.->` | Watch, observe, optional |
| **Thick** | `==>` | Data flow, high volume |
| **Dotted** | `-.-` | Weak relationship |

**Arrow Labels**:
```mermaid
A -->|Creates| B
C -.->|Watches| D
E ==>|Traffic| F
```

---

## Diagram Size Guidelines

### Optimal Diagram Size

**Goal**: Diagrams should be readable without horizontal scrolling

**Recommendations**:
- **Nodes per diagram**: < 15 (split into multiple diagrams if needed)
- **Depth**: < 5 levels of nesting (subgraphs)
- **Width**: Optimize for 1920px displays (most common)

**If diagram is too large**:
1. Split into multiple diagrams (e.g., separate "Create" and "Delete" flows)
2. Use subgraphs to collapse details
3. Create a high-level diagram + detailed sub-diagrams

---

### Complexity Management

**Simple Diagram** (< 10 nodes):
- Use single-level graph
- Minimal subgraphs

**Medium Diagram** (10-20 nodes):
- Use subgraphs for logical grouping
- Consider splitting into 2 diagrams

**Complex Diagram** (20+ nodes):
- **SPLIT INTO MULTIPLE DIAGRAMS**
- Create "Overview" + "Detail" diagrams
- Use references between diagrams

---

## Interconnect Mode Requirements

### MUST Show

✅ **Per-Node Databases**:
```mermaid
graph TB
    subgraph "Node 1"
        NBDB1[(Local NBDB<br/>Standalone)]
        SBDB1[(Local SBDB<br/>Standalone)]
    end

    subgraph "Node 2"
        NBDB2[(Local NBDB<br/>Standalone)]
        SBDB2[(Local SBDB<br/>Standalone)]
    end
```

✅ **Zone Controllers**:
```mermaid
graph TB
    subgraph "Node 1 (Zone 1)"
        Ctrl1[ovnkube-controller<br/>Zone Controller]
    end

    subgraph "Node 2 (Zone 2)"
        Ctrl2[ovnkube-controller<br/>Zone Controller]
    end
```

✅ **GENEVE Tunnels**:
```mermaid
graph LR
    OVS1[OVS<br/>Node 1] <-.->|GENEVE| OVS2[OVS<br/>Node 2]
```

---

### MUST NOT Show

❌ **Centralized Databases** (deprecated):
```mermaid
graph TB
    subgraph "Control Plane (WRONG)"
        NBDB[(Centralized NBDB<br/>RAFT Cluster)]
        SBDB[(Centralized SBDB<br/>RAFT Cluster)]
    end

    Node1 --> NBDB
    Node2 --> NBDB
```

❌ **ovnkube-master** (deprecated component):
```mermaid
graph TB
    Master[ovnkube-master]  # WRONG - deprecated
```

Use `ovnkube-cluster-manager` instead.

---

## Documentation Structure

### File Naming

**Pattern**: `[level]-[name].md`

**Examples**:
- `context.md` (C1 Context)
- `container.md` (C2 Container)
- `cluster-manager.md` (C3 Component)
- `service-load-balancing.md` (C4 Code)

**Avoid**: `ovn-kubernetes-architecture.md` (too generic)

---

### Diagram Placement

**Preferred**: Embed diagrams inline in markdown

````markdown
## Component Diagram

```mermaid
graph TB
    ...
```
````

**Avoid**: External image files (`.png`, `.svg`) for architecture diagrams
- Exception: Screenshots, photos, external diagrams

---

### Diagram Documentation

Each diagram MUST have:

1. **Title**: What does this diagram show?
2. **Context**: When to use this diagram
3. **Description**: Text explanation of diagram
4. **Legend** (if colors/icons are used)

**Example**:
````markdown
## Pod Creation Flow (Interconnect Mode)

**Context**: Understanding how a pod gets network connectivity

This diagram shows the interaction between ovnkube-controller (zone controller) and local NBDB when a pod is created.

```mermaid
sequenceDiagram
    ...
```

**Key Points**:
- Zone controller allocates IP from node subnet
- LSP created in LOCAL NBDB only
- No remote database access
````

---

## Validation Checklist

Before publishing a diagram, verify:

### Content Validation

- [ ] Uses Interconnect Mode ONLY (no Central Mode references)
- [ ] Shows correct components:
  - [ ] `ovnkube-cluster-manager` (not `ovnkube-master`)
  - [ ] `ovnkube-controller` per node (not centralized)
  - [ ] Local NBDB/SBDB per node (not centralized)
- [ ] Accurate relationships (verified against code)
- [ ] No deprecated terminology

### Style Validation

- [ ] Uses consistent color palette
- [ ] Arrow types match semantic meaning
- [ ] Labels are clear and concise
- [ ] CSS classes used for styling (not inline styles)
- [ ] Icons used sparingly (< 3 per diagram)

### Size Validation

- [ ] < 15 nodes (split if larger)
- [ ] Readable without horizontal scrolling
- [ ] Renders correctly in MkDocs build

### Documentation Validation

- [ ] Title present
- [ ] Context/when-to-use present
- [ ] Description explains diagram
- [ ] Legend provided (if needed)

---

## Common Diagram Patterns

### Pattern 1: Controller Architecture

**Template**:
````markdown
```mermaid
graph TB
    subgraph "Controller Name"
        WF[Watch Factory]
        Lister[Lister]
        Queue[Work Queue]
        Reconciler[Reconciler]
    end

    K8sAPI[Kubernetes API] -.->|Watch| WF
    WF --> Lister
    WF --> Queue
    Queue --> Reconciler
    Reconciler -->|Update| Resource
```
````

---

### Pattern 2: Database Access (Interconnect)

**Template**:
````markdown
```mermaid
graph TB
    subgraph "Zone (Node)"
        Ctrl[ovnkube-controller]
        NBDB[(Local NBDB<br/>Standalone)]
        SBDB[(Local SBDB<br/>Standalone)]
    end

    Ctrl -->|Write| NBDB
    NBDB --> northd
    northd --> SBDB
    SBDB --> ovn-controller
```
````

---

### Pattern 3: Request/Response Flow

**Template**:
````markdown
```mermaid
sequenceDiagram
    participant Client
    participant Server
    participant DB

    Client->>Server: Request
    Server->>DB: Query
    DB-->>Server: Result
    Server-->>Client: Response
```
````

---

## References

- **Mermaid Documentation**: https://mermaid.js.org/
- **C4 Model**: https://c4model.com/
- **MkDocs Mermaid Plugin**: https://github.com/fralau/mkdocs-mermaid2-plugin
- **Architecture Requirements**: [ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md)

---

## Examples

See these files for diagram examples:

- **C1 Context**: [docs/architecture/c4/context.md](../../architecture/c4/context.md)
- **C2 Container**: [docs/architecture/c4/container.md](../../architecture/c4/container.md)
- **C3 Components**: [docs/architecture/c4/components/](../../architecture/c4/components/)
- **C4 Code**: [docs/architecture/c4/code/](../../architecture/c4/code/)

---

## Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial diagram standards based on Week 2-3 learnings |

---

**Feedback**: Report issues at [GitHub Issues](https://github.com/ovn-org/ovn-kubernetes/issues)
