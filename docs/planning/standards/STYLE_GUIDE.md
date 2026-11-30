# OVN-Kubernetes Documentation Style Guide

**Version**: 1.0
**Last Updated**: 2026-04-16
**Status**: Active

---

## Purpose

This style guide ensures consistency, clarity, and maintainability across all ovn-kubernetes documentation. Follow these guidelines when creating or updating documentation.

---

## Audience

All documentation assumes the reader is a **software engineer** with:
- Proficiency in **Go** programming
- Understanding of **Kubernetes** concepts (Pods, Services, Controllers, Operators)
- Basic knowledge of **networking** concepts
- Familiarity with **CNI** (Container Network Interface) specifications

---

## Writing Principles

### 1. Clarity Over Cleverness
- Use simple, direct language
- Avoid jargon unless it's standard in the domain
- Define technical terms on first use
- Prefer active voice over passive voice

### 2. Accuracy is Paramount
- All code examples must be tested and working
- All references to code must include file paths and line numbers (when stable)
- Keep documentation synchronized with code changes

### 3. Completeness
- Cover all aspects of the feature being documented
- Include both "happy path" and edge cases
- Provide troubleshooting guidance

### 4. Maintainability
- Use automation where possible (code generation, link checking)
- Structure content for easy updates
- Include "last updated" dates on pages that change frequently

---

## Formatting Standards

### Markdown Syntax

Use **GitHub Flavored Markdown** with the following extensions:
- **Admonitions** for notes, warnings, tips
- **Code fencing** with language specification
- **Tables** for structured data
- **Mermaid diagrams** for visualizations

### Headings

```markdown
# Page Title (H1 - only one per page)

## Major Section (H2)

### Subsection (H3)

#### Minor Subsection (H4 - avoid if possible)
```

**Guidelines**:
- Use sentence case for headings (not Title Case)
- Make headings descriptive and specific
- Limit heading depth to H3 (H4 maximum)
- Use parallel structure within a section

### Code Blocks

Always specify the language for syntax highlighting:

````markdown
```go
func main() {
    fmt.Println("Hello, OVN-Kubernetes!")
}
```

```yaml
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: example
```

```bash
kubectl get egressips
```
````

**Guidelines**:
- Use 4-space indentation for code blocks
- Keep code examples under 50 lines (link to full examples if longer)
- Include comments for complex logic
- Test all code examples before publishing

### Code References

When referencing source code, use this format:

```markdown
See `pkg/ovn/controller/services/services_controller.go:123-145` for implementation details.
```

**Format**: `<file-path>:<line>` or `<file-path>:<start-line>-<end-line>`

**Guidelines**:
- Use relative paths from repository root
- Include line numbers for specific references
- Use permalinks (commit SHA) for stable references
- Update references when code moves

### Links

**Internal links** (within documentation):
```markdown
See [Controller Documentation](controllers/ovn-controller/services-controller.md) for details.
```

**External links**:
```markdown
Refer to [OVN Documentation](https://docs.ovn.org/) for more information.
```

**Guidelines**:
- Use relative paths for internal links
- Use descriptive link text (not "click here")
- Check links regularly with automated tools
- Prefer stable URLs over version-specific ones

### Lists

**Unordered lists**:
```markdown
- Item one
- Item two
  - Nested item
  - Another nested item
- Item three
```

**Ordered lists**:
```markdown
1. First step
2. Second step
3. Third step
```

**Guidelines**:
- Use `-` for unordered lists (not `*` or `+`)
- Use `1.` numbering for ordered lists (Markdown will auto-number)
- Keep list items parallel in structure
- Use ordered lists for sequences, unordered for collections

### Tables

```markdown
| Column 1 | Column 2 | Column 3 |
|----------|----------|----------|
| Value 1  | Value 2  | Value 3  |
| Value 4  | Value 5  | Value 6  |
```

**Guidelines**:
- Align pipes for readability in source
- Use header row with separators
- Keep tables under 6 columns (consider multiple tables if wider)
- Use markdown tables only for simple data (use diagrams for complex relationships)

### Admonitions

Use admonitions for special callouts:

```markdown
!!! note
    This is a note with additional information.

!!! warning
    This is a warning about potential issues.

!!! tip
    This is a helpful tip or best practice.

!!! danger
    This is a critical warning about dangerous operations.
```

**Types available**:
- `note` - Additional information
- `info` - Informational
- `tip` - Helpful suggestions
- `warning` - Cautions
- `danger` - Critical warnings
- `example` - Example usage

### Diagrams

#### Mermaid Diagrams

```markdown
```mermaid
graph LR
    A[Pod] --> B[Service]
    B --> C[Load Balancer]
    C --> D[Backend Pods]
```
```

**Guidelines**:
- Use Mermaid for sequence diagrams, flowcharts, state machines
- Keep diagrams focused (one concept per diagram)
- Use consistent styling (defined in theme)
- Include alt-text description for accessibility

#### PlantUML Diagrams (C4 Architecture)

```markdown
@startuml
!include https://raw.githubusercontent.com/plantuml-stdlib/C4-PlantUML/master/C4_Container.puml

Person(user, "Cluster Admin")
Container(ovnkube, "ovnkube-controller", "Go", "Manages network topology")
ContainerDb(ovndb, "OVN Database", "OVSDB", "Stores network config")

Rel(user, ovnkube, "Configures")
Rel(ovnkube, ovndb, "Reads/Writes")
@enduml
```

**Guidelines**:
- Use PlantUML for C4 architecture diagrams
- Store diagram source in `docs/architecture/diagrams/`
- Generate SVG/PNG for inclusion
- Maintain both source and rendered versions

---

## Content Structure

### Page Template

Every documentation page should follow this structure:

```markdown
# Page Title

> **Status**: [Draft/Review/Active]
> **Last Updated**: YYYY-MM-DD
> **Author**: [Author Name]

---

## Overview

[1-2 paragraph summary of what this page covers]

---

## [Main Content Sections]

[Organized by topic with clear headings]

---

## References

- [Link to related documentation]
- [Link to source code]
- [Link to external resources]

---

**Revision History**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | YYYY-MM-DD | [Author] | Initial documentation |
```

### Controller Documentation

Use the provided template: `docs/templates/controller-template.md`

**Required sections**:
1. Overview
2. Architecture
3. Reconciliation Logic
4. OVN Database Operations
5. Configuration
6. Testing Strategy
7. Code Examples
8. Metrics & Observability
9. References

### CRD Documentation

Use the provided template: `docs/templates/crd-template.md` (to be created in Week 1)

**Required sections**:
1. Overview
2. API Specification
3. Field Reference
4. Examples
5. Validation Rules
6. Status Conditions
7. Troubleshooting

### Traffic Flow Documentation

Use the provided template: `docs/templates/flow-template.md` (to be created in Week 1)

**Required sections**:
1. Overview
2. Sequence Diagram
3. Step-by-Step Flow
4. Components Involved
5. Packet Transformations
6. Troubleshooting

---

## Language & Tone

### Voice

- **Use active voice**: "The controller watches resources" (not "Resources are watched by the controller")
- **Use present tense**: "The controller reconciles state" (not "The controller will reconcile state")
- **Use imperative for instructions**: "Run the following command" (not "You should run the following command")

### Terminology

**Consistent terms**:
- **ovn-kubernetes** (lowercase, hyphenated)
- **OVN** (uppercase when referring to Open Virtual Network)
- **Kubernetes** (capitalized)
- **Pod** (capitalized when referring to Kubernetes resource)
- **controller** (lowercase unless part of a name like "Services Controller")

**Avoid**:
- Anthropomorphizing code ("the controller thinks", "the code knows")
- Vague pronouns ("this", "it" - be specific about what you're referring to)
- Unnecessary hedging ("basically", "essentially", "simply")

### Emojis

**Do not use emojis** in documentation unless:
- Explicitly requested by the documentation team
- Part of a status indicator (✅ ❌ ⏳)
- In informal communication (Slack, not docs)

---

## Examples

### Good Example

```markdown
## Services Controller

The Services Controller watches Kubernetes Service resources and creates
corresponding OVN Load_Balancer objects to implement service load balancing.

### Reconciliation Flow

When a Service is created:

1. The controller validates the Service spec
2. It generates Load_Balancer configuration based on endpoints
3. It creates or updates the OVN Load_Balancer via transaction
4. It updates the Service status with load balancer information

See `pkg/ovn/controller/services/services_controller.go:234-289` for the
reconciliation logic.
```

### Bad Example

```markdown
## Services Controller 🚀

The Services Controller basically watches Services and then it creates
Load Balancers in OVN. It's pretty simple actually! 😊

When you create a Service, the controller will think about what Load
Balancer configuration it needs and then it'll create it in the database.
This is done by the code in the services controller file.
```

**Problems**:
- Uses emojis unnecessarily
- Vague language ("basically", "pretty simple")
- Anthropomorphizing ("the controller will think")
- No specific code references
- Lacks detail

---

## File Organization

### Directory Structure

```
docs/
├── architecture/           # Architecture documentation
│   ├── c4/                # C4 diagrams
│   ├── decisions/         # ADRs
│   └── components/        # Component details
├── controllers/           # Controller documentation
│   ├── cluster-manager/  # Cluster manager controllers
│   ├── ovn-controller/   # OVN controllers
│   └── node/             # Node controllers
├── api-reference/        # API documentation
│   ├── crds/            # CRD specs
│   └── examples/        # Example manifests
├── traffic-flows/        # Network flow documentation
├── testing/              # Testing documentation
└── templates/            # Documentation templates
```

### File Naming

- Use lowercase with hyphens: `egress-ip-controller.md`
- Be descriptive: `pod-creation-workflow.md` (not `pods.md`)
- Use singular nouns: `controller.md` (not `controllers.md`) when documenting one thing
- Use plural nouns: `controllers/` directory (contains multiple controllers)

---

## Review Checklist

Before submitting documentation, verify:

- [ ] **Accuracy**: All information is current and correct
- [ ] **Completeness**: All required sections are present
- [ ] **Clarity**: Language is clear and concise
- [ ] **Code**: All code examples are tested and working
- [ ] **Links**: All links are valid (internal and external)
- [ ] **Formatting**: Markdown syntax is correct
- [ ] **Diagrams**: All diagrams render correctly
- [ ] **Spelling**: No spelling errors (run spellcheck)
- [ ] **Grammar**: Proper grammar and punctuation
- [ ] **Consistency**: Follows this style guide

---

## Automated Checks

The following automated checks run on all documentation:

1. **Link checker**: Validates all links (internal and external)
2. **Markdown linter**: Checks markdown syntax
3. **YAML validator**: Validates example YAML files
4. **Build test**: Ensures documentation builds without errors
5. **Diagram renderer**: Validates Mermaid diagrams

See `.github/workflows/docs-build.yml` for CI/CD configuration.

---

## Questions?

- Review examples in existing documentation
- Check the [Contribution Guide](CONTRIBUTING_DOCS.md)
- Ask in the documentation channel
- Open an issue with the "documentation" label

---

## References

- [MkDocs Material Documentation](https://squidfunk.github.io/mkdocs-material/)
- [Markdown Guide](https://www.markdownguide.org/)
- [Google Developer Documentation Style Guide](https://developers.google.com/style)
- [Kubernetes Documentation Style Guide](https://kubernetes.io/docs/contribute/style/)

---

**Document Control**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial style guide |
