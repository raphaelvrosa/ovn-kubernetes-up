# Mike Deployment Guide

**Multi-Version Documentation with Mike**

This guide provides step-by-step instructions for deploying and managing multi-version documentation using mike with MkDocs Material.

**Tool**: mike v2.2.0
**Date**: April 22, 2026

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [First-Time Setup](#first-time-setup)
3. [Deploying Your First Version](#deploying-your-first-version)
4. [Deploying Subsequent Versions](#deploying-subsequent-versions)
5. [Managing Versions](#managing-versions)
6. [Local Testing](#local-testing)
7. [Troubleshooting](#troubleshooting)
8. [Quick Reference](#quick-reference)

---

## Prerequisites

### Required

- ✅ GitHub Pages enabled (see `GITHUB_PAGES_PREREQUISITES.md`)
- ✅ Workflow permissions configured (read/write)
- ✅ Python 3.11+ with virtual environment
- ✅ Mike 2.2.0 installed (`pip install mike==2.2.0`)
- ✅ Git repository with gh-pages branch

### Verify Installation

```bash
# Activate virtual environment
source docs-venv/bin/activate

# Check mike version
mike --version
# Expected: mike 2.2.0

# Check MkDocs
mkdocs --version
# Expected: mkdocs, version 1.6.1 ...
```

---

## First-Time Setup

### Step 1: Verify Configuration

**Check mkdocs.yml** has mike configuration:

```yaml
plugins:
  - mike:
      alias_type: symlink
      redirect_template: null
      deploy_prefix: ''
      canonical_version: null
      version_selector: true

extra:
  version:
    provider: mike
    default: latest
```

**Verify**:
```bash
grep -A 5 "mike:" mkdocs.yml
grep -A 2 "version:" mkdocs.yml
```

### Step 2: Test Local Build

Before deploying, ensure documentation builds successfully:

```bash
# Activate environment
source docs-venv/bin/activate

# Build documentation
mkdocs build --strict

# Expected output:
# INFO - Building documentation to directory: .../site
# INFO - Documentation built in X.XX seconds
```

### Step 3: Check Git Status

```bash
# Verify you're on the correct branch
git branch --show-current
# Expected: master or main

# Ensure working tree is clean
git status
# Expected: nothing to commit, working tree clean
```

---

## Deploying Your First Version

### Overview

The first deployment creates the initial version (typically `1.0`) and sets up the version switcher.

### Step 1: Prepare for Deployment

```bash
# Navigate to repository root
cd /path/to/ovn-kubernetes

# Activate virtual environment
source docs-venv/bin/activate

# Verify mike is available
which mike
```

### Step 2: Deploy v1.0

**Using Deployment Script** (Recommended):

```bash
./docs/scripts/deploy-version.sh 1.0 latest stable
```

**Manual Deployment**:

```bash
# Deploy version 1.0 with aliases
mike deploy --push --update-aliases 1.0 latest stable

# Set default version
mike set-default --push latest
```

**What This Does**:
1. Builds documentation with MkDocs
2. Creates version `1.0` in gh-pages branch
3. Creates `latest` symlink pointing to `1.0`
4. Creates `stable` symlink pointing to `1.0`
5. Sets `latest` as the default version (root URL)
6. Pushes to gh-pages branch

### Step 3: Verify Deployment

```bash
# List deployed versions
mike list

# Expected output:
# 1.0 [latest, stable] (default)
```

### Step 4: Check Live Site

Wait 2-5 minutes for GitHub Pages to deploy, then:

```bash
# Check deployment
./docs/scripts/verify-deployment.sh https://ovn-org.github.io/ovn-kubernetes/

# Check version URLs
curl -I https://ovn-org.github.io/ovn-kubernetes/1.0/
curl -I https://ovn-org.github.io/ovn-kubernetes/latest/
curl -I https://ovn-org.github.io/ovn-kubernetes/stable/
curl -I https://ovn-org.github.io/ovn-kubernetes/

# All should return HTTP 200
```

### Step 5: Test Version Switcher

1. Open https://ovn-org.github.io/ovn-kubernetes/
2. Look for version switcher (top right corner)
3. Click version switcher
4. Verify "1.0 (latest, stable)" appears
5. Try switching versions (currently only one)

---

## Deploying Subsequent Versions

### Deploy v1.1 (Minor Release)

When releasing v1.1 of OVN-Kubernetes:

**Step 1: Update Documentation**
```bash
# Make all documentation updates for v1.1
# Update version-specific content
# Update examples, compatibility matrices
```

**Step 2: Tag Release**
```bash
git tag -a v1.1-docs -m "Documentation for OVN-Kubernetes v1.1"
git push origin v1.1-docs
```

**Step 3: Deploy**
```bash
# Deploy v1.1 and move 'latest' alias
./docs/scripts/deploy-version.sh 1.1 latest

# After testing (1-2 months), move 'stable' alias
./docs/scripts/deploy-version.sh 1.1 stable
```

**Result**:
```
1.0 [stable]
1.1 [latest] (default)
```

### Deploy v2.0 (Major Release)

When releasing v2.0 (breaking changes):

```bash
# Deploy v2.0 with both aliases
./docs/scripts/deploy-version.sh 2.0 latest stable

# Result:
# 1.0
# 1.1
# 2.0 [latest, stable] (default)
```

### Deploy Dev Version

For development/unreleased features:

```bash
# Deploy dev version (no aliases)
./docs/scripts/deploy-version.sh dev

# Result:
# 1.0
# 1.1 [stable]
# 2.0 [latest] (default)
# dev
```

---

## Managing Versions

### List All Versions

```bash
./docs/scripts/manage-versions.sh list

# Output:
# Deployed Documentation Versions
# ==================================
#
# 1.0
# 1.1 [stable]
# 2.0 [latest] * (default)
# dev
```

### Delete a Version

```bash
# Delete development version
./docs/scripts/manage-versions.sh delete dev

# Confirm deletion
# Version removed from gh-pages
```

### Change Default Version

```bash
# Set v2.0 as default
./docs/scripts/manage-versions.sh set-default 2.0

# Now https://ovn-org.github.io/ovn-kubernetes/ points to 2.0
```

### Update Version Title

```bash
# Add descriptive title
./docs/scripts/manage-versions.sh retitle 1.0 "Version 1.0 (Legacy)"

# Version switcher will show: "Version 1.0 (Legacy)"
```

### Move an Alias

To move `stable` from v1.1 to v2.0:

```bash
# Re-deploy v2.0 with stable alias
./docs/scripts/deploy-version.sh 2.0 latest stable

# This removes 'stable' from 1.1 and adds to 2.0
```

---

## Local Testing

### Serve with Version Switcher

Before deploying, test the version switcher locally:

```bash
# Serve all deployed versions locally
./docs/scripts/manage-versions.sh serve

# Or manually:
mike serve

# Open browser to: http://localhost:8000/
# Version switcher will show all deployed versions
```

### Test Specific Version

```bash
# Serve specific version
mike serve 1.0

# Open browser to: http://localhost:8000/
```

### Build Without Deploying

```bash
# Test build for version 1.0
mike deploy 1.0 --no-push

# Check build in site/ directory
ls -la site/
```

---

## Troubleshooting

### Issue: "ERROR: Branch gh-pages doesn't exist"

**Cause**: gh-pages branch not yet created

**Solution**:
```bash
# Create gh-pages branch (mike does this automatically on first deploy)
git checkout --orphan gh-pages
git reset --hard
git commit --allow-empty -m "Initialize gh-pages branch"
git push origin gh-pages
git checkout master
```

Or just deploy - mike will create the branch:
```bash
./docs/scripts/deploy-version.sh 1.0 latest stable
```

---

### Issue: Version Not Appearing in Switcher

**Cause**: Deployment failed or configuration issue

**Diagnosis**:
```bash
# Check deployed versions
mike list

# Check gh-pages branch
git fetch origin
git log origin/gh-pages --oneline -10

# Check mkdocs.yml configuration
grep -A 5 "mike:" mkdocs.yml
```

**Solution**:
```bash
# Re-deploy version
./docs/scripts/deploy-version.sh X.Y latest

# Clear browser cache
# Wait for GitHub Pages CDN (5-10 minutes)
```

---

### Issue: "Permission denied" on Push

**Cause**: Insufficient permissions or authentication issue

**Solution**:
```bash
# Check git remote
git remote -v

# Verify GitHub authentication
gh auth status

# Ensure workflow permissions (if using CI/CD)
# Settings → Actions → General → Workflow permissions
# Select: Read and write permissions
```

---

### Issue: Version Shows Old Content

**Cause**: Cached content

**Solution**:
```bash
# Re-deploy version
./docs/scripts/deploy-version.sh X.Y

# Force reload in browser (Ctrl+Shift+R)
# Wait for CDN propagation (up to 10 minutes)

# Clear GitHub Pages cache (via Settings)
```

---

### Issue: Links Broken After Deployment

**Cause**: Version-specific URLs or absolute paths

**Solution**:
- Use relative links: `../other-page.md` not `/other-page.md`
- Avoid hardcoding version numbers in links
- Test links locally with `mike serve`

---

### Issue: Default Version Not Working

**Cause**: Default not set or symlink broken

**Solution**:
```bash
# Set default explicitly
./docs/scripts/manage-versions.sh set-default latest

# Verify
mike list
# Should show: * next to default version
```

---

## Quick Reference

### Common Workflows

**Deploy First Version**:
```bash
./docs/scripts/deploy-version.sh 1.0 latest stable
```

**Deploy New Minor Version**:
```bash
./docs/scripts/deploy-version.sh 1.1 latest
```

**Deploy New Major Version**:
```bash
./docs/scripts/deploy-version.sh 2.0 latest stable
```

**Update Dev from Main**:
```bash
git checkout main
git pull
./docs/scripts/deploy-version.sh dev
git checkout master
```

**List Versions**:
```bash
./docs/scripts/manage-versions.sh list
```

**Delete Version**:
```bash
./docs/scripts/manage-versions.sh delete X.Y
```

**Change Default**:
```bash
./docs/scripts/manage-versions.sh set-default latest
```

**Local Testing**:
```bash
./docs/scripts/manage-versions.sh serve
```

---

### URL Structure

After deployment, versions are accessible at:

```
https://ovn-org.github.io/ovn-kubernetes/           → latest (default)
https://ovn-org.github.io/ovn-kubernetes/latest/    → latest alias
https://ovn-org.github.io/ovn-kubernetes/stable/    → stable alias
https://ovn-org.github.io/ovn-kubernetes/1.0/       → specific version
https://ovn-org.github.io/ovn-kubernetes/1.1/       → specific version
https://ovn-org.github.io/ovn-kubernetes/dev/       → development version
```

---

### Mike Command Reference

| Command | Purpose |
|---------|---------|
| `mike deploy <version> [aliases]` | Deploy a version |
| `mike deploy <version> --push` | Deploy and push to remote |
| `mike deploy --update-aliases` | Update aliases on deploy |
| `mike list` | List all deployed versions |
| `mike delete <version>` | Delete a version |
| `mike delete --all` | Delete all versions |
| `mike set-default <version>` | Set default version |
| `mike serve` | Serve locally with version switcher |
| `mike serve <version>` | Serve specific version |
| `mike retitle <version> <title>` | Change version title |

---

### Script Reference

| Script | Purpose |
|--------|---------|
| `deploy-version.sh <version> [aliases]` | Deploy version with aliases |
| `manage-versions.sh list` | List all versions |
| `manage-versions.sh delete <version>` | Delete a version |
| `manage-versions.sh set-default <version>` | Set default version |
| `manage-versions.sh serve` | Serve locally |
| `manage-versions.sh retitle <version> <title>` | Update version title |

---

## Best Practices

### ✅ DO

- **Test locally** before deploying (`mike serve`)
- **Tag releases** in git for traceability
- **Update dev regularly** from main branch
- **Use aliases** for latest and stable
- **Document version changes** in release notes
- **Verify deployment** after pushing
- **Keep stable stable** - minimal changes

### ❌ DON'T

- **Don't skip testing** - always test before deploy
- **Don't delete versions** without warning users
- **Don't hardcode** version numbers in URLs
- **Don't deploy** with uncommitted changes
- **Don't forget** to update aliases
- **Don't modify** gh-pages branch manually

---

## Additional Resources

- **Mike Documentation**: https://github.com/jimporter/mike
- **Versioning Strategy**: `VERSIONING_STRATEGY.md`
- **GitHub Pages Setup**: `GITHUB_PAGES_PREREQUISITES.md`
- **MkDocs Material**: https://squidfunk.github.io/mkdocs-material/

---

## Support

For issues or questions:

1. Check this guide and troubleshooting section
2. Review `VERSIONING_STRATEGY.md`
3. Check mike GitHub issues
4. Create issue in repository

---

**Document Created**: April 22, 2026
**Author**: Documentation Team with Claude Code
**Status**: Active
**Last Updated**: April 22, 2026

---

**End of Mike Deployment Guide**
