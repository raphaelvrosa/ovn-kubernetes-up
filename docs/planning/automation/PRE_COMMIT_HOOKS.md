# Pre-commit Hooks Guide

**OVN-Kubernetes Documentation Quality Automation**

This guide explains how to install and use pre-commit hooks to automatically validate documentation changes before committing.

**Last Updated**: April 22, 2026
**Status**: Active

---

## Table of Contents

1. [Overview](#overview)
2. [Installation](#installation)
3. [Usage](#usage)
4. [Available Hooks](#available-hooks)
5. [Troubleshooting](#troubleshooting)
6. [Configuration](#configuration)
7. [Best Practices](#best-practices)

---

## Overview

### What are Pre-commit Hooks?

Pre-commit hooks are automated checks that run **before** you commit code. They help catch issues early:

- **Formatting problems** (trailing whitespace, line endings)
- **Documentation issues** (broken links, invalid diagrams, missing sections)
- **Syntax errors** (invalid YAML, JSON, markdown)
- **Code quality** (linting, style violations)

### Why Use Them?

✅ **Catch issues before CI/CD** - Faster feedback loop
✅ **Consistent quality** - All contributors follow same standards
✅ **Save time** - Automated fixes for common issues
✅ **Better reviews** - Reviewers focus on content, not formatting

### What Gets Checked?

| Hook | What It Checks | Speed | Auto-fix |
|------|----------------|-------|----------|
| `trailing-whitespace` | Trailing spaces/tabs | Fast | Yes |
| `end-of-file-fixer` | Missing newline at EOF | Fast | Yes |
| `check-yaml` | YAML syntax | Fast | No |
| `check-json` | JSON syntax | Fast | No |
| `markdown-lint` | Markdown formatting, headings | Medium | Partial |
| `check-diagrams` | Mermaid diagram syntax | Fast | No |
| `check-api-examples` | API example validity | Fast | No |
| `check-controller-docs-completeness` | Required controller sections | Fast | No |

---

## Installation

### Prerequisites

- **Python 3.11+** (verify: `python3 --version`)
- **Git repository** (must be in ovn-kubernetes repo)
- **Virtual environment** (recommended)

### Step 1: Create Virtual Environment (Recommended)

```bash
# In repository root
python3 -m venv docs-venv
source docs-venv/bin/activate  # On Linux/Mac
# OR
docs-venv\Scripts\activate  # On Windows
```

### Step 2: Install Dependencies

```bash
# Install all documentation requirements (includes pre-commit)
pip install -r docs/requirements.txt

# OR install only pre-commit
pip install pre-commit>=3.6.0
```

### Step 3: Install Git Hooks

```bash
# Install pre-commit hooks into .git/hooks/
pre-commit install

# Verify installation
pre-commit --version
# Expected: pre-commit 3.6.0 (or higher)
```

**Success!** You should see:
```
pre-commit installed at .git/hooks/pre-commit
```

---

## Usage

### Automatic (Recommended)

Once installed, hooks run automatically on `git commit`:

```bash
# Make your changes
vim docs/controllers/new-controller.md

# Stage changes
git add docs/controllers/new-controller.md

# Commit - hooks run automatically
git commit -m "Add new controller documentation"
```

**What happens**:
1. Pre-commit runs all applicable hooks
2. If all hooks pass → commit succeeds ✅
3. If any hook fails → commit blocked ❌
4. Fix issues and try again

### Manual Testing

Run hooks manually **before** committing:

```bash
# Run all hooks on all files
pre-commit run --all-files

# Run all hooks on staged files only
pre-commit run

# Run specific hook on all files
pre-commit run markdown-lint --all-files

# Run on specific file(s)
pre-commit run --files docs/README.md

# Run specific hook on specific files
pre-commit run check-diagrams --files docs/architecture/diagrams.md
```

### Skipping Hooks (Use Sparingly!)

**Skip all hooks** (not recommended):
```bash
git commit --no-verify -m "Emergency fix"
```

**Skip specific hook**:
```bash
SKIP=markdown-lint git commit -m "WIP: draft documentation"
```

**Skip multiple hooks**:
```bash
SKIP=markdown-lint,check-diagrams git commit -m "WIP"
```

⚠️ **Warning**: Skipped hooks still run in CI/CD. Your PR may fail checks.

---

## Available Hooks

### Built-in Hooks

These are provided by the `pre-commit-hooks` repository:

#### `trailing-whitespace`

**What**: Removes trailing spaces and tabs
**Auto-fix**: Yes
**Speed**: Fast

**Example**:
```
Before: "This line has trailing spaces   "
After:  "This line has trailing spaces"
```

#### `end-of-file-fixer`

**What**: Ensures files end with a newline
**Auto-fix**: Yes
**Speed**: Fast

#### `mixed-line-ending`

**What**: Fixes mixed CRLF/LF line endings (forces LF)
**Auto-fix**: Yes
**Speed**: Fast

#### `check-yaml`

**What**: Validates YAML syntax
**Auto-fix**: No
**Speed**: Fast
**Files**: `*.yaml`, `*.yml`

**Example error**:
```
yaml.scanner.ScannerError: mapping values are not allowed here
  in "test.yaml", line 5, column 12
```

#### `check-json`

**What**: Validates JSON syntax
**Auto-fix**: No
**Speed**: Fast
**Files**: `*.json`

#### `check-added-large-files`

**What**: Prevents commits of files >500KB
**Auto-fix**: No
**Speed**: Fast
**Config**: `--maxkb=500`

#### `check-merge-conflict`

**What**: Detects merge conflict markers
**Auto-fix**: No
**Speed**: Fast

**Example detection**:
```
<<<<<<< HEAD
=======
>>>>>>> branch-name
```

---

### Documentation Hooks (Custom)

These are OVN-Kubernetes-specific linters:

#### `markdown-lint`

**What**: Validates markdown formatting and structure
**Auto-fix**: Partial (some issues)
**Speed**: Medium
**Files**: `docs/**/*.md`
**Script**: `docs/scripts/lint-docs.py`

**Checks**:
- Frontmatter structure
- Heading hierarchy (no skipped levels)
- Line length (<120 characters)
- Trailing whitespace
- File naming conventions
- Required sections

**Example error**:
```
❌ docs/example.md:25
   [heading-skip-level] Heading level jumps from 1 to 3 (skipped level 2)
```

**Fix**:
```markdown
# Title (level 1)

### Skipped level 2 ❌

# Title (level 1)

## Proper level 2 ✅
```

#### `check-diagrams`

**What**: Validates Mermaid diagram syntax
**Auto-fix**: No
**Speed**: Fast
**Files**: `docs/**/*.md`
**Script**: `docs/scripts/check-diagrams.py`

**Checks**:
- Diagram type detection
- Balanced brackets/parentheses
- Graph direction validity
- Sequence diagram syntax
- C4 diagram syntax

**Example error**:
```
❌ docs/architecture/overview.md:42
   [syntax] Cannot detect Mermaid diagram type
```

**Fix**:
```markdown
Bad:
```mermaid
nodeA --> nodeB
```

Good:
```mermaid
graph TD
    nodeA --> nodeB
```

#### `check-api-examples`

**What**: Validates YAML/JSON API examples
**Auto-fix**: No
**Speed**: Fast
**Files**: `docs/api-reference/**/*.md`
**Script**: `docs/scripts/validate-api-examples.py`

**Checks**:
- YAML/JSON syntax
- Required Kubernetes fields (apiVersion, kind, metadata)
- Field types
- Example completeness

**Example error**:
```
❌ docs/api-reference/crds/egressip.md:123
   [required-field] Missing required field: kind
```

**Fix**:
```yaml
# Bad (partial example)
spec:
  egressIPs:
    - 192.168.1.100

# Good (complete resource)
apiVersion: k8s.ovn.org/v1
kind: EgressIP
metadata:
  name: example
spec:
  egressIPs:
    - 192.168.1.100
```

**Note**: This hook only runs on `docs/api-reference/**/*.md` files to avoid false positives on non-API documentation.

#### `check-controller-docs-completeness`

**What**: Verifies controller docs have required sections
**Auto-fix**: No
**Speed**: Fast
**Files**: `docs/controllers/*.md` (excludes `index.md`)
**Script**: `docs/scripts/check-controller-completeness.py`

**Required sections**:
- Overview
- Responsibilities
- Architecture
- Reconciliation Logic
- Code Structure

**Recommended sections** (warnings):
- Dependencies
- Configuration
- Testing
- Troubleshooting

**Example error**:
```
❌ docs/controllers/new-controller.md
   Missing 2 required section(s)
     - Architecture
     - Code Structure
```

**Fix**: Add missing sections to your controller documentation using the template.

---

### Python Linting Hooks

#### `ruff` (Linter)

**What**: Fast Python linter
**Auto-fix**: Yes (some issues)
**Speed**: Very Fast
**Files**: `docs/scripts/**/*.py`

**Checks**:
- Code style (PEP 8)
- Common bugs
- Import sorting
- Unused imports
- Complexity

#### `ruff-format` (Formatter)

**What**: Fast Python formatter
**Auto-fix**: Yes
**Speed**: Very Fast
**Files**: `docs/scripts/**/*.py`

**What it does**: Formats Python code consistently (similar to Black)

---

### YAML Linting Hook

#### `yamllint`

**What**: Strict YAML linting
**Auto-fix**: No
**Speed**: Fast
**Files**: `*.yaml`, `*.yml` (excludes `mkdocs.yml`, vendor, test)
**Config**: Line length max 120, document-start disabled

**Example error**:
```
test.yaml
  5:81      error    line too long (89 > 120 characters)  (line-length)
  8:1       error    trailing spaces  (trailing-spaces)
```

---

## Troubleshooting

### Hook Failed - How Do I Fix It?

1. **Read the error message** - It tells you exactly what's wrong
2. **Fix the issue** in your file
3. **Re-stage** the file: `git add <file>`
4. **Retry commit**: `git commit -m "..."`

### Common Issues

#### Issue: "pre-commit: command not found"

**Cause**: pre-commit not installed or not in PATH

**Solution**:
```bash
# Activate virtual environment
source docs-venv/bin/activate

# Install pre-commit
pip install pre-commit

# Verify
pre-commit --version
```

#### Issue: "No module named 'yaml'"

**Cause**: Missing Python dependencies

**Solution**:
```bash
# Install all requirements
pip install -r docs/requirements.txt
```

#### Issue: Hook fails with "Permission denied"

**Cause**: Script not executable

**Solution**:
```bash
chmod +x docs/scripts/*.py
```

#### Issue: "FileNotFoundError: [Errno 2] No such file or directory: './docs/scripts/lint-docs.py'"

**Cause**: Running from wrong directory

**Solution**:
```bash
# Always run from repository root
cd /path/to/ovn-kubernetes
git commit -m "..."
```

#### Issue: Hooks too slow

**Solution 1**: Run hooks only on changed files (default behavior)
```bash
# Fast - only staged files
git commit
```

**Solution 2**: Skip slow hooks for local commits, let CI run them
```bash
# Skip link checker (slow when checking external URLs)
SKIP=check-links git commit -m "..."
```

#### Issue: False positives from API validator

**Expected behavior**: The API example validator may report errors for partial YAML examples that show only specific fields.

**Solution**: If you're documenting partial examples (not complete Kubernetes resources), either:
1. Add a comment explaining it's a partial example
2. Show the complete resource structure
3. Skip the hook for that commit if it's a known false positive

### Getting Help

**Error output unclear?**
```bash
# Run hook manually with verbose output
pre-commit run markdown-lint --files docs/README.md --verbose
```

**Need to test specific scenario?**
```bash
# Test hooks without committing
./docs/scripts/test-pre-commit-hooks.sh
```

**Still stuck?**
- Check `.pre-commit-config.yaml` for hook configuration
- Review `docs/PHASE8_WEEK29-30_LINTING_BASELINE.md` for known issues
- Ask in #ovn-kubernetes-docs Slack channel

---

## Configuration

### Custom Configuration

Edit `.pre-commit-config.yaml` to customize hooks:

**Skip hook for certain files**:
```yaml
hooks:
  - id: markdown-lint
    exclude: ^(vendor/|test/|node_modules/)
```

**Change hook arguments**:
```yaml
hooks:
  - id: check-yaml
    args: ['--unsafe', '--allow-multiple-documents']
```

**Disable a hook**:
```yaml
# Comment out or remove the hook entry
# - id: markdown-lint
```

**Add additional hooks**:
```yaml
repos:
  - repo: https://github.com/pre-commit/mirrors-prettier
    rev: v3.1.0
    hooks:
      - id: prettier
        types_or: [markdown, yaml]
```

### Per-Repository Settings

**Skip hooks globally** (not recommended):
```bash
# Add to .git/config
git config --local core.hooksPath /dev/null
```

**Uninstall hooks**:
```bash
pre-commit uninstall
```

---

## Best Practices

### DO ✅

1. **Install hooks early** - Set up before making changes
2. **Run manually first** - Test with `pre-commit run --all-files` after setup
3. **Fix issues incrementally** - Don't let problems pile up
4. **Use auto-fixes** - Let hooks fix formatting automatically
5. **Read error messages** - They tell you exactly what to fix
6. **Keep hooks updated** - Run `pre-commit autoupdate` monthly
7. **Test before pushing** - Run `pre-commit run --all-files` before PR

### DON'T ❌

1. **Don't skip hooks habitually** - They exist for a reason
2. **Don't disable hooks permanently** - Fix issues instead
3. **Don't commit with `--no-verify`** - CI will catch it anyway
4. **Don't ignore warnings** - They indicate quality issues
5. **Don't modify hook scripts** - Update configuration instead

### Workflow Recommendations

**For new documentation**:
```bash
# 1. Create your documentation
vim docs/controllers/new-controller.md

# 2. Test hooks before committing
pre-commit run --files docs/controllers/new-controller.md

# 3. Fix any issues
# Edit file...

# 4. Commit (hooks run automatically)
git add docs/controllers/new-controller.md
git commit -m "Add new controller documentation"
```

**For bulk changes**:
```bash
# 1. Make changes to multiple files

# 2. Run hooks on all changed files
pre-commit run --all-files

# 3. Review and fix issues

# 4. Commit
git add -A
git commit -m "Update documentation"
```

**For quick fixes**:
```bash
# 1. Make small change
vim docs/README.md

# 2. Stage and commit (hooks run automatically)
git add docs/README.md
git commit -m "Fix typo in README"

# 3. If hooks fail, fix and try again
```

---

## Integration with CI/CD

Pre-commit hooks are the **first line of defense**. CI/CD is the **second line**.

### Local (Pre-commit)
- ✅ Fast feedback
- ✅ Catches issues before push
- ✅ Can auto-fix some issues
- ❌ Can be skipped by user

### CI/CD (GitHub Actions)
- ✅ Mandatory (cannot skip)
- ✅ Runs on all PRs
- ✅ Blocks merging if failed
- ❌ Slower feedback (minutes vs seconds)

**Best practice**: Use both! Pre-commit for fast local feedback, CI/CD for enforcement.

---

## Updating Hooks

### Update Pre-commit

```bash
# Update pre-commit itself
pip install --upgrade pre-commit

# Update hook repositories
pre-commit autoupdate

# Re-install hooks
pre-commit install
```

### Monthly Maintenance

```bash
# 1. Update pre-commit
pip install --upgrade pre-commit

# 2. Update hook versions
pre-commit autoupdate

# 3. Test updated hooks
pre-commit run --all-files

# 4. Commit changes to .pre-commit-config.yaml
git add .pre-commit-config.yaml
git commit -m "Update pre-commit hooks"
```

---

## Additional Resources

**Pre-commit Framework**:
- Official docs: https://pre-commit.com
- Hook repository: https://github.com/pre-commit/pre-commit-hooks

**OVN-Kubernetes Specific**:
- Linting baseline: `docs/PHASE8_WEEK29-30_LINTING_BASELINE.md`
- Testing guide: Run `./docs/scripts/test-pre-commit-hooks.sh`
- CI/CD workflow: `.github/workflows/docs-lint.yml`

**Linter Documentation**:
- Documentation linter: `docs/scripts/lint-docs.py --help`
- Link checker: `docs/scripts/check-links.py --help`
- Diagram checker: `docs/scripts/check-diagrams.py --help`
- API validator: `docs/scripts/validate-api-examples.py --help`
- Controller completeness: `docs/scripts/check-controller-completeness.py --help`

---

## Quick Reference

```bash
# Installation
pip install pre-commit
pre-commit install

# Run hooks
pre-commit run                    # Staged files only
pre-commit run --all-files        # All files
pre-commit run <hook-id>          # Specific hook
pre-commit run --files <file>     # Specific file

# Skip hooks
SKIP=<hook-id> git commit         # Skip one hook
git commit --no-verify            # Skip all (not recommended)

# Maintenance
pre-commit autoupdate             # Update hook versions
pre-commit clean                  # Clean cached repos
pre-commit uninstall              # Remove hooks

# Testing
./docs/scripts/test-pre-commit-hooks.sh  # Test all hooks
```

---

**Document Created**: April 22, 2026
**Author**: Documentation Team with Claude Code
**Status**: Active
**Last Updated**: April 22, 2026

---

**End of Pre-commit Hooks Guide**
