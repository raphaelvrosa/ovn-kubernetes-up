# Documentation PR Review Checklist

> **Last Updated**: 2026-04-16
> **For**: Documentation Reviewers
> **Status**: Active

---

## Overview

This checklist helps reviewers provide consistent, thorough reviews of documentation pull requests.

**Review Goals**:
1. **Accuracy**: Information is technically correct
2. **Completeness**: Documentation answers user questions
3. **Clarity**: Easy to understand for target audience
4. **Compliance**: Follows project standards
5. **Quality**: Professional and polished

---

## Quick Review (< 5 minutes)

For **minor changes** (typos, small fixes, broken links):

- [ ] Change is correct
- [ ] No new errors introduced
- [ ] Builds successfully
- [ ] **Approve** if all checks pass

---

## Full Review (15-60 minutes)

For **substantial changes** (new documentation, major updates, rewrites):

### 1. Technical Accuracy ⚙️

**Critical**: Incorrect documentation is worse than no documentation.

- [ ] **Information is factually correct**
  - [ ] Verified against code (spot-check critical claims)
  - [ ] Matches current behavior (not outdated)
  - [ ] Version-specific info clearly marked

- [ ] **Code examples work**
  - [ ] Syntax is valid
  - [ ] Commands execute successfully
  - [ ] Output matches what's shown
  - [ ] No security issues (credentials, secrets)

- [ ] **API references are accurate**
  - [ ] CRD fields match actual CRD
  - [ ] Types are correct
  - [ ] Defaults are accurate
  - [ ] Required vs. optional fields correct

- [ ] **Architecture diagrams are correct**
  - [ ] Shows Interconnect Mode (NOT Central Mode)
  - [ ] Component relationships accurate
  - [ ] Data flows match implementation
  - [ ] No deprecated components shown

**If unsure about accuracy**: Request review from subject matter expert.

---

### 2. Completeness 📋

**Goal**: Reader can accomplish their goal after reading.

- [ ] **Prerequisites are listed**
  - [ ] Required tools/versions
  - [ ] Required permissions
  - [ ] Pre-existing configuration

- [ ] **Core content is present**
  - [ ] What (what is this?)
  - [ ] Why (why does it exist/why use it?)
  - [ ] How (how to use it?)
  - [ ] When (when to use it vs. alternatives?)

- [ ] **Examples are included**
  - [ ] Basic example (happy path)
  - [ ] Advanced example (if applicable)
  - [ ] Real-world use case (if applicable)

- [ ] **Troubleshooting section** (for guides/tutorials)
  - [ ] Common issues listed
  - [ ] Symptoms described
  - [ ] Solutions provided

- [ ] **Related links present**
  - [ ] Links to related controllers/features
  - [ ] Links to API references
  - [ ] Links to architecture docs

**Missing critical information?** Request additions before approving.

---

### 3. Clarity 📖

**Goal**: Target audience can understand without external help.

- [ ] **Target audience is appropriate**
  - [ ] Technical level matches audience
  - [ ] No assumed knowledge without explanation
  - [ ] Jargon defined or avoided

- [ ] **Structure is logical**
  - [ ] Flows from general to specific
  - [ ] Headings form clear outline
  - [ ] Subsections are cohesive
  - [ ] No circular dependencies

- [ ] **Language is clear**
  - [ ] Active voice (preferred)
  - [ ] Simple, direct sentences
  - [ ] Consistent terminology
  - [ ] No ambiguous pronouns (it, this, that)

- [ ] **Formatting aids comprehension**
  - [ ] Code blocks are highlighted
  - [ ] Lists break up dense text
  - [ ] Tables organize data
  - [ ] Admonitions highlight important info

**Confusing sections?** Suggest specific improvements.

---

### 4. Style Compliance 🎨

**Goal**: Consistent look and feel across all documentation.

- [ ] **Follows [STYLE_GUIDE.md](STYLE_GUIDE.md)**
  - [ ] Markdown syntax correct
  - [ ] Heading levels consistent
  - [ ] Code block languages specified
  - [ ] Admonitions used correctly

- [ ] **Interconnect Mode ONLY** ([ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md))
  - [ ] No `ovnkube-master` references
  - [ ] No "Central Mode" (except in deprecation notes)
  - [ ] Shows local databases per node
  - [ ] Shows ovnkube-controller per node

- [ ] **Diagrams follow [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md)**
  - [ ] Uses Mermaid (not external images)
  - [ ] Consistent color palette
  - [ ] Arrow types match semantics
  - [ ] Styling uses CSS classes
  - [ ] Diagram has title and description

- [ ] **Formatting consistency**
  - [ ] Consistent heading capitalization
  - [ ] Consistent list formatting
  - [ ] Consistent code fence style
  - [ ] Consistent table formatting

**Style violations?** Point to specific guide sections.

---

### 5. Technical Checks ✅

**Goal**: Documentation builds and renders correctly.

- [ ] **Build succeeds**
  - [ ] `mkdocs build --strict` passes
  - [ ] No build warnings
  - [ ] No broken internal links

- [ ] **Diagrams render correctly**
  - [ ] Mermaid syntax is valid
  - [ ] Diagrams display in preview
  - [ ] No syntax errors in dev tools console

- [ ] **Code blocks work**
  - [ ] Language highlighting correct
  - [ ] No unclosed fences
  - [ ] Special characters escaped

- [ ] **Links are valid**
  - [ ] Internal links use relative paths
  - [ ] External links are reachable
  - [ ] No dead links
  - [ ] Anchors exist (#section-name)

- [ ] **Images work** (if any)
  - [ ] Image files exist
  - [ ] Paths are correct
  - [ ] Alt text present
  - [ ] Reasonable file size

**Build failures?** Request fixes before approving.

---

### 6. Metadata & Organization 📁

**Goal**: Documentation is findable and maintainable.

- [ ] **File placement correct**
  - [ ] In appropriate directory
  - [ ] Follows naming convention
  - [ ] Doesn't duplicate existing content

- [ ] **Navigation updated** (if new page)
  - [ ] Added to `mkdocs.yml` nav
  - [ ] Or uses awesome-pages plugin config
  - [ ] Linked from parent page

- [ ] **Frontmatter present** (if required)
  - [ ] Title
  - [ ] Status
  - [ ] Last Updated date
  - [ ] Author (optional)

- [ ] **Document control table**
  - [ ] Version number
  - [ ] Date
  - [ ] Author
  - [ ] Change description

**Organizational issues?** Suggest better placement.

---

## Review Rubric

**Rate the PR** (1-5 stars):

| Stars | Meaning | Action |
|-------|---------|--------|
| ⭐⭐⭐⭐⭐ | Excellent - no changes needed | Approve immediately |
| ⭐⭐⭐⭐ | Good - minor improvements suggested | Request changes (non-blocking) |
| ⭐⭐⭐ | Adequate - needs improvements | Request changes |
| ⭐⭐ | Needs work - significant issues | Request changes + offer help |
| ⭐ | Major problems - should be rewritten | Suggest closing + new approach |

---

## Review Comments Best Practices

### Writing Effective Comments

**DO**:
- ✅ Be specific: "Line 42: This command will fail if X is not installed"
- ✅ Suggest fixes: "Consider rephrasing as: ..."
- ✅ Explain why: "This terminology is deprecated because..."
- ✅ Ask questions: "Did you test this on version X?"
- ✅ Praise good work: "Great example! Very clear."

**DON'T**:
- ❌ Be vague: "This section needs work"
- ❌ Just point out problems: "Wrong"
- ❌ Be condescending: "Everyone knows that..."
- ❌ Nitpick excessively: Focus on substance over style
- ❌ Demand perfection: Good is better than perfect

### Comment Categories

**Tag your comments** to set expectations:

- **[nit]**: Minor nitpick, non-blocking
- **[suggestion]**: Improvement idea, not required
- **[question]**: Asking for clarification
- **[blocking]**: Must be fixed before merge
- **[typo]**: Spelling/grammar error

**Example**:
```
[nit] Line 15: "it's" should be "its" (possessive)

[blocking] Line 42: This command requires cluster-admin privileges.
Please add a note about required permissions.

[suggestion] Consider adding a diagram to illustrate the flow.
```

---

## Approval Guidelines

### When to Approve

**Approve if**:
- All critical issues resolved
- No blocking technical errors
- Style compliance is good
- Minor suggestions can be addressed later

### When to Request Changes

**Request changes if**:
- Technical accuracy issues
- Missing critical content
- Major style violations
- Build failures
- Broken links

### When to Comment Without Blocking

**Comment (don't block) if**:
- Minor style inconsistencies
- Suggestions for improvement
- Questions about approach
- Nice-to-have additions

---

## Special Cases

### Architecture Documentation

**Extra scrutiny for**:
- Accuracy of component relationships
- Interconnect Mode compliance
- Diagram clarity
- No deprecated components

**Review with**:
- [ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md)
- [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md)
- Actual code (if claiming specific behavior)

---

### Controller Documentation

**Extra scrutiny for**:
- Accurate description of reconciliation logic
- Correct NBDB/SBDB operations
- Proper use of controller template
- Code examples match actual implementation

**Review with**:
- [controller-template.md](../../templates/controller-template.md)
- Controller source code
- Existing controller docs for consistency

---

### API Reference (CRD)

**Extra scrutiny for**:
- Accurate field descriptions
- Correct types and defaults
- Valid examples
- Accurate validation rules

**Review with**:
- Actual CRD YAML in `go-controller/pkg/crd/`
- Generated CRD from code
- Integration test examples

---

### Tutorials/Guides

**Extra scrutiny for**:
- Step-by-step clarity
- Tested commands
- Expected outputs shown
- Troubleshooting section

**Review with**:
- Test environment (run commands)
- Different user perspectives
- Common failure scenarios

---

## After Review

### If Changes Requested

**Reviewer's next steps**:
1. Monitor for author's response
2. Re-review when updated
3. Approve when satisfied
4. Or escalate if blocked

### If Approved

**Reviewer's next steps**:
1. Click "Approve" button
2. Add positive comment (optional)
3. Notify author if urgent

### If Stalled

**After 1 week of inactivity**:
1. Ping author with friendly reminder
2. Offer to help if stuck
3. Close PR if abandoned (> 2 weeks)

---

## Reviewer Checklist Summary

Quick checklist for copy/paste into review comment:

```markdown
## Review Checklist

### Technical Accuracy
- [ ] Information is correct
- [ ] Code examples work
- [ ] API references accurate

### Completeness
- [ ] Prerequisites listed
- [ ] Core content present
- [ ] Examples included
- [ ] Troubleshooting (if applicable)

### Clarity
- [ ] Target audience appropriate
- [ ] Structure is logical
- [ ] Language is clear

### Style Compliance
- [ ] Follows STYLE_GUIDE.md
- [ ] Interconnect Mode only
- [ ] Diagrams follow standards

### Technical Checks
- [ ] Builds successfully
- [ ] Diagrams render
- [ ] Links work

### Metadata
- [ ] Correct file placement
- [ ] Navigation updated
- [ ] Document control present

## Overall Assessment

⭐⭐⭐⭐⭐ (Rate 1-5)

## Comments

[Your detailed comments here]
```

---

## References

- [CONTRIBUTING_DOCS.md](CONTRIBUTING_DOCS.md) - Contribution guide
- [DOCUMENTATION_WORKFLOW.md](DOCUMENTATION_WORKFLOW.md) - Full workflow
- [STYLE_GUIDE.md](STYLE_GUIDE.md) - Writing standards
- [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md) - Diagram standards
- [ARCHITECTURE_REQUIREMENTS.md](../roadmap/ARCHITECTURE_REQUIREMENTS.md) - Interconnect Mode requirements

---

## Document Control

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2026-04-16 | Documentation Team | Initial PR review checklist |

---

**Questions?** Ask in `#ovn-kubernetes-docs` or tag `@ovn-org/ovn-kubernetes-docs` in GitHub!
