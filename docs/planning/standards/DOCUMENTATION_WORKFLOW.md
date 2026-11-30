# Documentation Workflow

> **Last Updated**: 2026-04-16
> **Applies To**: All documentation contributors
> **Status**: Active

---

## Overview

This document describes the end-to-end workflow for creating, reviewing, and publishing documentation in the OVN-Kubernetes project.

**Workflow Stages**:
1. Planning & Ideation
2. Drafting
3. Review & Iteration
4. Quality Assurance
5. Publishing
6. Maintenance

---

## Stage 1: Planning & Ideation

### Before You Write

**Ask yourself**:
- What problem does this documentation solve?
- Who is the target audience?
- What should readers be able to do after reading?
- Is there existing documentation to update instead?

### Check Existing Resources

1. **Search existing docs**: `grep -r "topic" docs/`
2. **Check roadmap**: [DOCUMENTATION_ROADMAP.md](../roadmap/DOCUMENTATION_ROADMAP.md)
3. **Check schedule**: [DOCUMENTATION_SCHEDULE.md](../roadmap/DOCUMENTATION_SCHEDULE.md)
4. **Check open issues**: GitHub issues with `documentation` label

### Create an Issue (for major work)

**When to create an issue**:
- New documentation sections
- Major rewrites
- Significant reorganization

**When NOT to create an issue**:
- Typo fixes
- Small clarifications
- Broken link fixes

**Issue template**:
```markdown
## What needs to be documented?

[Description of the topic]

## Target audience

- [ ] Cluster administrators
- [ ] Application developers
- [ ] OVN-Kubernetes developers
- [ ] Other: ___

## Proposed structure

- Section 1: ...
- Section 2: ...

## Acceptance criteria

- [ ] Criterion 1
- [ ] Criterion 2
```

---

## Stage 2: Drafting

### 1. Set Up Your Environment

See [CONTRIBUTING_DOCS.md - Local Setup](CONTRIBUTING_DOCS.md#local-setup)

### 2. Choose the Right Template

| Document Type | Template | Location |
|---------------|----------|----------|
| Controller documentation | [controller-template.md](../../templates/controller-template.md) | `docs/controllers/` |
| CRD API reference | [crd-template.md](../../templates/crd-template.md) | `docs/api-reference/` |
| Traffic flow | [flow-template.md](../../templates/flow-template.md) | `docs/flows/` |
| Feature guide | [STYLE_GUIDE.md](STYLE_GUIDE.md) | `docs/features/` |
| Architecture diagram | [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md) | `docs/architecture/c4/` |

### 3. Create Your Branch

```bash
git checkout -b docs/your-topic-name
```

**Branch naming convention**:
- `docs/add-egressip-controller` - New documentation
- `docs/fix-service-typo` - Fixes
- `docs/update-networkpolicy-examples` - Updates
- `docs/refactor-architecture` - Restructuring

### 4. Write Your Content

**Follow these standards**:
- [x] Use Interconnect Mode ONLY (see [ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md))
- [x] Follow [STYLE_GUIDE.md](STYLE_GUIDE.md)
- [x] Use Mermaid for diagrams (see [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md))
- [x] Include code examples
- [x] Add troubleshooting sections
- [x] Link to related documentation

**Drafting tips**:
- Write in small, focused chunks
- Test code examples as you write
- Build and preview frequently (`mkdocs serve`)
- Commit often with descriptive messages

### 5. Local Preview

**Build and serve**:
```bash
# From project root
source docs-venv/bin/activate
mkdocs serve
```

**View**: http://127.0.0.1:8000

**Check**:
- Navigation works
- Links are not broken
- Diagrams render correctly
- Code blocks have syntax highlighting
- Tables are formatted properly

---

## Stage 3: Review & Iteration

### Self-Review Checklist

Before submitting for review:

**Content**:
- [ ] Accurate (verified against code/behavior)
- [ ] Complete (answers reader's questions)
- [ ] Clear (no jargon without explanation)
- [ ] Concise (no unnecessary words)
- [ ] Well-structured (logical flow)

**Technical**:
- [ ] Code examples tested
- [ ] Commands work as shown
- [ ] Outputs are realistic
- [ ] Screenshots up-to-date (if any)

**Style**:
- [ ] Follows [STYLE_GUIDE.md](STYLE_GUIDE.md)
- [ ] Uses Interconnect Mode only
- [ ] Diagrams follow [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md)
- [ ] Consistent terminology
- [ ] No typos or grammar errors

**Links**:
- [ ] All internal links work
- [ ] All external links work
- [ ] Links use relative paths (internal)
- [ ] No dead links

---

## Stage 4: Quality Assurance

### Automated Checks

**Local checks** (run before pushing):

```bash
# Build documentation (strict mode)
mkdocs build --strict

# Validate diagrams
python docs/scripts/validate_diagrams.py

# Check YAML files
yamllint -c docs/.yamllint.yml docs/

# Check for deprecated terms
grep -r "ovnkube-master\|Central Mode" docs/ --exclude-dir=images --exclude="ARCHITECTURE_REQUIREMENTS.md"
```

**CI/CD checks** (run automatically on PR):

GitHub Actions will automatically run:
- ✅ MkDocs build (strict mode)
- ✅ Link checking (lychee)
- ✅ YAML validation (yamllint)
- ✅ Interconnect Mode compliance check
- ✅ Diagram validation

**Fix any failures before requesting review.**

### Manual Review

**Review your own PR**:
1. Read the entire PR diff on GitHub
2. Check the "Files changed" tab
3. Look for:
   - Unintended changes
   - Debug code left in
   - TODOs or placeholders
   - Sensitive information (credentials, IPs)

---

## Stage 5: Publishing

### Submit Pull Request

**PR Title**:
```
docs: Add EgressIP controller documentation

OR

docs: Fix typo in service load balancing

OR

docs: Update NetworkPolicy examples for Interconnect Mode
```

**PR Description Template**:
```markdown
## What does this PR do?

[Brief description]

## What type of documentation change is this?

- [ ] New documentation
- [ ] Bug fix (typo, broken link, incorrect info)
- [ ] Enhancement (improve clarity, add examples)
- [ ] Refactoring (reorganize, restructure)

## Related Issue

Closes #[issue number] (if applicable)

## Documentation Preview

[Link to deployed preview, if available]

## Checklist

- [ ] Follows [STYLE_GUIDE.md](STYLE_GUIDE.md)
- [ ] Uses Interconnect Mode only (see [ARCHITECTURE_REQUIREMENTS.md](ARCHITECTURE_REQUIREMENTS.md))
- [ ] Code examples tested
- [ ] Diagrams follow [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md)
- [ ] All links work
- [ ] Builds successfully (`mkdocs build --strict`)
- [ ] Automated checks pass
```

### Request Review

**Automatic reviewers**:
- GitHub will automatically request review based on [CODEOWNERS](../../../.github/CODEOWNERS)

**Additional reviewers** (optional):
- Subject matter experts for technical accuracy
- Native English speakers for grammar/clarity

### Address Review Comments

**How to respond**:
1. **Acknowledge**: "Good catch, will fix"
2. **Discuss**: "I think X because Y. What do you think?"
3. **Push back**: "I disagree because..." (with reasoning)

**Making changes**:
```bash
# Make changes based on feedback
git add docs/...
git commit -m "docs: Address review comments"
git push origin docs/your-topic-name
```

**Mark conversations as resolved** when addressed.

---

## Stage 6: Maintenance

### Documentation Lifecycle

Documentation doesn't end at merge:

**Immediate** (within 1 week):
- Monitor for issues reported by readers
- Fix any critical errors quickly

**Short-term** (within 1 month):
- Incorporate feedback from users
- Update based on code changes

**Long-term** (quarterly):
- Review for accuracy (code may have changed)
- Update for new features
- Deprecate outdated content
- Improve based on analytics (if available)

### Updating Documentation

**When code changes**:
- Documentation should change in **same PR** as code
- Use `docs: ` prefix in commit message

**When feedback is received**:
- Open issue for tracking
- Prioritize based on impact
- Fix quickly for critical errors

### Deprecating Documentation

**When a feature is deprecated**:
1. Add deprecation notice at top of page
2. Link to replacement/migration guide
3. Update table of contents
4. Archive (move to `docs/archive/`) after 2 releases

**Deprecation notice format**:
```markdown
> **⚠️ DEPRECATED**
> This feature is deprecated as of v1.x and will be removed in v2.0.
> Use [New Feature](link) instead. See [Migration Guide](link).
```

---

## Workflow Diagram

```mermaid
graph TB
    Start([Documentation Need]) --> Check{Exists?}
    Check -->|Yes| Update[Update Existing]
    Check -->|No| Plan[1. Planning]

    Plan --> Issue{Major Change?}
    Issue -->|Yes| CreateIssue[Create GitHub Issue]
    Issue -->|No| Draft[2. Drafting]
    CreateIssue --> Draft

    Update --> Draft

    Draft --> SelfReview[3. Self-Review]
    SelfReview --> QA[4. Quality Assurance]

    QA --> Build{Build Pass?}
    Build -->|No| Fix[Fix Issues]
    Fix --> Build
    Build -->|Yes| PR[5. Create PR]

    PR --> CICheck{CI Pass?}
    CICheck -->|No| Fix
    CICheck -->|Yes| Review[Peer Review]

    Review --> Approved{Approved?}
    Approved -->|No| Address[Address Comments]
    Address --> Review
    Approved -->|Yes| Merge[Merge]

    Merge --> Deploy[6. Deploy]
    Deploy --> Monitor[Monitor & Maintain]

    style Start fill:#27AE60,color:#fff
    style Merge fill:#4A90E2,color:#fff
    style Deploy fill:#4A90E2,color:#fff
```

---

## Roles & Responsibilities

### Documentation Author

**Responsibilities**:
- Write accurate, clear, complete documentation
- Test code examples
- Follow style and diagram standards
- Address review comments
- Maintain documentation over time

**Time commitment**: Varies (1 hour for typo fix to 20+ hours for major feature)

---

### Documentation Reviewer

**Responsibilities**:
- Review for technical accuracy
- Check for clarity and completeness
- Verify style guide compliance
- Test code examples (critical changes only)
- Provide constructive feedback

**Time commitment**: 15-60 minutes per PR

**Reviewer checklist**: See [PR_REVIEW_CHECKLIST.md](#pr-review-checklist)

---

### Documentation Maintainer

**Responsibilities**:
- Triage documentation issues
- Coordinate documentation efforts
- Maintain documentation roadmap
- Update templates and standards
- Monitor documentation quality

**Time commitment**: 4-8 hours per week

---

## PR Review Checklist

**For reviewers**: Use this checklist when reviewing documentation PRs.

### Technical Accuracy

- [ ] Information is correct (verified against code/behavior)
- [ ] Code examples work as shown
- [ ] Commands produce expected output
- [ ] API references match actual API
- [ ] Version-specific information is noted

### Completeness

- [ ] Answers the "what", "why", and "how"
- [ ] Includes prerequisites
- [ ] Includes troubleshooting (for guides)
- [ ] Links to related documentation
- [ ] Has examples

### Clarity

- [ ] Target audience is clear
- [ ] Structure is logical
- [ ] Language is simple and direct
- [ ] Jargon is explained or avoided
- [ ] Consistent terminology

### Style Compliance

- [ ] Follows [STYLE_GUIDE.md](STYLE_GUIDE.md)
- [ ] Uses Interconnect Mode only (no Central Mode)
- [ ] Diagrams follow [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md)
- [ ] Consistent formatting (headings, lists, code blocks)
- [ ] No typos or grammar errors

### Technical

- [ ] Builds without errors (`mkdocs build --strict`)
- [ ] All links work
- [ ] Diagrams render correctly
- [ ] Code blocks have language tags
- [ ] Images have alt text (if any)

### Metadata

- [ ] File named correctly
- [ ] Placed in correct directory
- [ ] Added to navigation (if needed)
- [ ] Document control table present

---

## Tools & Resources

### Documentation Tools

| Tool | Purpose | Installation |
|------|---------|--------------|
| **MkDocs** | Static site generator | `pip install mkdocs` |
| **MkDocs Material** | Theme | `pip install mkdocs-material` |
| **Mermaid** | Diagrams | Included in theme |
| **lychee** | Link checker | GitHub Action |
| **yamllint** | YAML validation | `pip install yamllint` |

### Templates

- [controller-template.md](../../templates/controller-template.md)
- [crd-template.md](../../templates/crd-template.md)
- [flow-template.md](../../templates/flow-template.md)

### Style Guides

- [STYLE_GUIDE.md](STYLE_GUIDE.md) - Writing standards
- [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md) - Diagram standards
- [ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md) - Interconnect Mode requirements

### Scripts

- `docs/scripts/validate_diagrams.py` - Diagram validation
- `mkdocs serve` - Local preview server
- `mkdocs build --strict` - Strict build (fails on warnings)

---

## Metrics & Success Criteria

### Documentation Quality Metrics

**Tracked metrics**:
- Build success rate (target: 100%)
- Broken link count (target: 0)
- Page views (via analytics, if enabled)
- Issue resolution time (target: < 7 days for critical)

**Quality indicators**:
- Few documentation bugs filed
- Positive community feedback
- High search ranking (external docs)
- Low bounce rate (if analytics enabled)

---

## Getting Help

**Questions about workflow?**
- Open an issue with `documentation` label
- Ask in `#ovn-kubernetes-docs` Slack channel (if exists)
- Tag `@ovn-org/ovn-kubernetes-docs` in GitHub

**Questions about content?**
- Ask the component owner (see [CODEOWNERS](../../../.github/CODEOWNERS))
- Review existing documentation for similar topics
- Check code comments and commit messages

**Questions about tools?**
- MkDocs: https://www.mkdocs.org/
- Mermaid: https://mermaid.js.org/
- Style Guide: [STYLE_GUIDE.md](STYLE_GUIDE.md)

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial documentation workflow |

---

**Next Steps**: Ready to contribute? See [CONTRIBUTING_DOCS.md](CONTRIBUTING_DOCS.md)!
