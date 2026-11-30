# Contributing to OVN-Kubernetes Documentation

**Welcome!** Thank you for your interest in improving ovn-kubernetes documentation. This guide will help you contribute effectively.

---

## Quick Start

1. **Read the [Style Guide](STYLE_GUIDE.md)** - Understand our documentation standards
2. **Find an area to contribute** - See [What to Document](#what-to-document)
3. **Set up your environment** - See [Local Setup](#local-setup)
4. **Make your changes** - Follow the [Workflow](#contribution-workflow)
5. **Submit a pull request** - See [PR Guidelines](#pull-request-guidelines)

---

## What to Document

### High Priority Areas

Check the [Documentation Schedule](../roadmap/DOCUMENTATION_SCHEDULE.md) for current priorities.

**Current needs** (Phase 1):
- [ ] C4 architecture diagrams
- [ ] Controller documentation (use template)
- [ ] Traffic flow documentation
- [ ] Testing guides

**Always welcome**:
- Fixing typos and grammar
- Improving clarity
- Adding examples
- Updating outdated information
- Adding troubleshooting content

### Finding Work

**Option 1**: Check open issues with `documentation` label
**Option 2**: Review [DOCUMENTATION_ROADMAP.md](../roadmap/DOCUMENTATION_ROADMAP.md) for planned work
**Option 3**: Suggest improvements based on your experience

---

## Local Setup

### Prerequisites

- **Git**
- **Python 3.11+**
- **Text editor** (VS Code, vim, etc.)

### Setup Steps

1. **Fork and clone the repository**:
   ```bash
   git clone https://github.com/YOUR_USERNAME/ovn-kubernetes.git
   cd ovn-kubernetes
   ```

2. **Create a virtual environment**:
   ```bash
   python3 -m venv docs-venv
   source docs-venv/bin/activate
   ```

3. **Install dependencies**:
   ```bash
   pip install -r docs/requirements.txt
   ```

4. **Verify installation**:
   ```bash
   mkdocs --version
   mkdocs build
   ```

5. **Serve documentation locally**:
   ```bash
   mkdocs serve
   ```

   Open http://127.0.0.1:8000 in your browser.

For detailed build instructions, see [BUILD_GUIDE.md](../publishing/BUILD_GUIDE.md).

---

## Contribution Workflow

### 1. Create a Branch

```bash
git checkout -b docs/your-feature-name
```

**Branch naming**:
- `docs/feature-name` - For new documentation
- `docs/fix-controller-typo` - For fixes
- `docs/update-egressip-examples` - For updates

### 2. Make Changes

**Use the appropriate template**:
- **Controller docs**: `docs/templates/controller-template.md`
- **CRD docs**: `docs/templates/crd-template.md`
- **Traffic flow docs**: `docs/templates/flow-template.md`

**Follow the style guide**:
- Review [STYLE_GUIDE.md](STYLE_GUIDE.md)
- Use clear, concise language
- Include code examples where appropriate
- Add diagrams for complex flows

### 3. Preview Your Changes

```bash
# Serve with live reload
mkdocs serve

# Build to check for errors
mkdocs build --strict
```

**Check for**:
- Proper rendering
- Working links
- Correct diagrams
- No build warnings/errors

### 4. Test Your Changes

**Manual checks**:
- [ ] All links work (internal and external)
- [ ] Code examples are correct and tested
- [ ] Diagrams render properly
- [ ] Markdown syntax is correct
- [ ] Follows style guide

**Automated checks** (will run in CI):
- Markdown linting
- Link checking
- Build validation
- YAML validation (for examples)

### 5. Commit Your Changes

```bash
git add docs/path/to/your/file.md
git commit -m "docs: add controller documentation for Services

- Add comprehensive Services controller documentation
- Include reconciliation flow diagrams
- Add troubleshooting section

Related to #issue-number"
```

**Commit message format**:
- Start with `docs:` prefix
- Use imperative mood ("add" not "added")
- Keep first line under 72 characters
- Add detailed description if needed
- Reference related issues

### 6. Push and Create PR

```bash
git push origin docs/your-feature-name
```

Then create a pull request on GitHub.

---

## Pull Request Guidelines

### PR Title Format

```
docs: <brief description>
```

**Examples**:
- `docs: add EgressIP controller documentation`
- `docs: fix broken links in architecture guide`
- `docs: update service load balancing flow diagram`

### PR Description Template

```markdown
## Description

[Describe what documentation you added/changed and why]

## Type of Change

- [ ] New documentation
- [ ] Documentation update
- [ ] Fix (typo, broken link, etc.)
- [ ] Diagram/visual improvement

## Checklist

- [ ] Followed the [Style Guide](STYLE_GUIDE.md)
- [ ] Used appropriate template
- [ ] Tested locally with `mkdocs serve`
- [ ] All links are valid
- [ ] Code examples are tested
- [ ] Diagrams render correctly
- [ ] Spell-checked content

## Related Issues

Fixes #issue-number
```

### Review Process

1. **Automated checks** run on your PR
2. **Reviewer** will check for:
   - Accuracy
   - Completeness
   - Clarity
   - Style guide compliance
3. **Address feedback** if requested
4. **Approval** and merge

**Response time**: Expect initial review within 2-3 business days

---

## Documentation Types

### Controller Documentation

**When**: Documenting a controller (25+ controllers need documentation)

**Template**: `docs/templates/controller-template.md`

**Location**: `docs/controllers/[category]/[controller-name].md`

**Required sections**:
- Overview (purpose, deployment, source files)
- Architecture (C4 diagram, watches, manages)
- Reconciliation Logic (algorithm, state machine, error handling)
- OVN Database Operations
- Configuration
- Testing Strategy
- Code Examples
- Metrics & Observability
- References

**Tips**:
- Read existing controller docs for examples
- Include actual code references with line numbers
- Test all code examples
- Create sequence diagrams for complex flows

---

### CRD Documentation

**When**: Documenting a Custom Resource Definition

**Template**: `docs/templates/crd-template.md`

**Location**: `docs/api-reference/crds/[crd-name]/`

**Required sections**:
- Overview (API version, scope, purpose)
- API Specification
- Field Reference (detailed field descriptions)
- Examples (basic, advanced, multi-instance)
- Validation Rules
- Status Conditions
- Troubleshooting
- Related Controllers

**Tips**:
- Extract field information from `types.go`
- Validate examples against actual CRD schema
- Include real-world use cases
- Document all validation rules

---

### Traffic Flow Documentation

**When**: Documenting how network traffic flows through the system

**Template**: `docs/templates/flow-template.md`

**Location**: `docs/traffic-flows/[category]/[flow-name].md`

**Required sections**:
- Overview (flow type, components, trigger)
- High-Level Flow (sequence diagram)
- Detailed Step-by-Step Flow
- Component Details
- Packet Transformations (if applicable)
- OVN Database Operations
- Configuration Examples
- Sequence Diagrams
- Observability (logs, metrics, events)
- Troubleshooting

**Tips**:
- Use Mermaid for sequence diagrams
- Include packet-level details for data plane flows
- Link to related controller documentation
- Add ovnkube-trace examples

---

## Writing Guidelines

### Language & Style

✅ **Do**:
- Use active voice: "The controller watches resources"
- Use present tense: "The service creates load balancers"
- Be specific: "The EgressIP controller" not "the controller"
- Include examples
- Link to related documentation

❌ **Don't**:
- Use passive voice: "Resources are watched"
- Use future tense: "The controller will watch"
- Be vague: "this", "it", "that" without context
- Include opinions or speculation
- Use emojis (except status indicators)

### Code Examples

**Always**:
- Specify language for syntax highlighting
- Test code examples before including
- Keep examples under 50 lines
- Include comments for complex logic
- Provide context (what the code does)

**Example**:
````markdown
```go
// Create ACL for pod egress traffic
acl := &nbdb.ACL{
    Direction: nbdb.ACLDirectionFromLport,
    Priority:  1000,
    Match:     fmt.Sprintf("ip4.src == %s", podIP),
    Action:    nbdb.ACLActionAllow,
}
```
````

### Diagrams

**Mermaid diagrams**:
- Use for sequence diagrams, flowcharts, state machines
- Keep diagrams focused (one concept per diagram)
- Add titles and labels
- Use consistent styling

**Example**:
````markdown
```mermaid
sequenceDiagram
    participant Pod
    participant Service
    participant LoadBalancer

    Pod->>Service: Request
    Service->>LoadBalancer: Route
    LoadBalancer->>Pod: Response
```
````

---

## Review Checklist

Before submitting your PR, verify:

### Content

- [ ] Accurate information (verified against code)
- [ ] Complete coverage of topic
- [ ] Clear and concise language
- [ ] Appropriate level of detail
- [ ] Links to related documentation

### Technical

- [ ] Code examples tested and working
- [ ] File paths and line numbers correct
- [ ] All links valid (internal and external)
- [ ] Diagrams render correctly
- [ ] YAML/JSON examples are valid

### Style

- [ ] Follows [Style Guide](STYLE_GUIDE.md)
- [ ] Uses appropriate template
- [ ] Consistent formatting
- [ ] Proper markdown syntax
- [ ] No spelling/grammar errors

### Build

- [ ] `mkdocs build --strict` passes
- [ ] No warnings in build output
- [ ] Renders correctly in browser
- [ ] Navigation works properly

---

## Getting Help

### Documentation Questions

- **Style questions**: See [STYLE_GUIDE.md](STYLE_GUIDE.md)
- **Technical questions**: Check existing documentation or ask in issues
- **Tool questions**: See [BUILD_GUIDE.md](../publishing/BUILD_GUIDE.md)
- **Process questions**: This guide or open an issue

### Communication Channels

- **GitHub Issues**: For bugs, questions, discussions
- **Pull Requests**: For code review and feedback
- **Community Meetings**: See [MEETINGS.md](../../../MEETINGS.md)

### Useful Resources

- [MkDocs Material Documentation](https://squidfunk.github.io/mkdocs-material/)
- [Mermaid Diagram Syntax](https://mermaid-js.github.io/mermaid/)
- [Markdown Guide](https://www.markdownguide.org/)
- [Kubernetes Documentation Style](https://kubernetes.io/docs/contribute/style/)

---

## Recognition

Contributors to documentation will be:
- Listed in commit history
- Mentioned in release notes (for significant contributions)
- Acknowledged in the documentation itself (for major sections)

Thank you for helping make ovn-kubernetes documentation better! 🙏

---

## FAQ

### Q: I found a typo. Do I need to open an issue first?

**A**: No! For small fixes (typos, grammar, broken links), you can directly submit a PR.

### Q: How do I test code examples?

**A**: Set up a local ovn-kubernetes development environment and test the examples there. See the developer guide for setup instructions.

### Q: Can I use AI tools to help write documentation?

**A**: Yes, but always review and test the output. You are responsible for accuracy.

### Q: What if I don't know how something works?

**A**: Ask in an issue! Document what you learn in the process.

### Q: How often should documentation be updated?

**A**: Documentation should be updated whenever code changes. Aim for docs-as-code: documentation changes in the same PR as code changes.

### Q: Can I reorganize the documentation structure?

**A**: Major restructuring should be discussed in an issue first. Small improvements can be included in PRs.

---

**Questions not answered here?** Open an issue with the `documentation` label!

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial contribution guide |
