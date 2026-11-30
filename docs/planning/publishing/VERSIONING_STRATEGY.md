# Documentation Versioning Strategy

**OVN-Kubernetes Documentation**

This document defines the versioning strategy for OVN-Kubernetes documentation, including version naming conventions, release process, deprecation policy, and maintenance guidelines.

**Version**: 1.0
**Date**: April 22, 2026
**Status**: Active

---

## Table of Contents

1. [Overview](#overview)
2. [Version Naming Convention](#version-naming-convention)
3. [Version Aliases](#version-aliases)
4. [Release Process](#release-process)
5. [Version Lifecycle](#version-lifecycle)
6. [Deprecation Policy](#deprecation-policy)
7. [Maintenance Guidelines](#maintenance-guidelines)
8. [Implementation with Mike](#implementation-with-mike)

---

## Overview

### Purpose

Multi-version documentation allows users to access documentation specific to their installed version of OVN-Kubernetes while maintaining historical documentation for reference and migration planning.

### Goals

- **Accessibility**: Users can easily find documentation for their specific version
- **Clarity**: Clear indication of which documentation version matches which software version
- **Maintenance**: Sustainable process for maintaining multiple versions
- **Migration**: Support users upgrading between versions

### Tool

We use [mike](https://github.com/jimporter/mike) (v2.2.0) for multi-version documentation management with MkDocs Material.

---

## Version Naming Convention

### Format

Documentation versions follow the OVN-Kubernetes release versioning:

```
MAJOR.MINOR[.PATCH]
```

**Examples**:
- `1.0` - Major version 1, minor version 0
- `1.1` - Major version 1, minor version 1
- `2.0` - Major version 2, minor version 0
- `1.0.1` - Patch release (optional, for documentation-only updates)

### Version Correlation

| Documentation Version | OVN-Kubernetes Version | Notes |
|----------------------|------------------------|-------|
| `1.0` | v1.0.x | First stable release |
| `1.1` | v1.1.x | Minor release |
| `2.0` | v2.0.x | Major release |

**Mapping Rule**: Documentation version matches the MAJOR.MINOR of the software release.

### Special Versions

- `dev` - Development/unreleased version (main branch)
- `latest` - Alias for most recent stable version
- `stable` - Alias for recommended production version

---

## Version Aliases

### Standard Aliases

| Alias | Points To | Purpose |
|-------|-----------|---------|
| `latest` | Newest version | Most recent stable release |
| `stable` | Production version | Recommended for production use |
| `dev` | Development | Unreleased features (main branch) |

### Alias Management

**Default Version**: `latest` (what users see at the root URL)

**Alias Updates**:
- `latest` - Updated with every new release
- `stable` - Updated when a version is deemed production-ready (usually after 1-2 months)
- `dev` - Automatically built from main branch

### Examples

```bash
# Deploy v1.0 as first stable version
./deploy-version.sh 1.0 latest stable

# Deploy v1.1, move latest
./deploy-version.sh 1.1 latest

# After 1-2 months, if 1.1 is stable
./manage-versions.sh set-default 1.1
# Manually update stable alias in next deployment

# Deploy v2.0, move both aliases
./deploy-version.sh 2.0 latest stable
```

---

## Release Process

### Step 1: Pre-Release Preparation

Before releasing a new documentation version:

1. **Content Freeze**
   - Complete all documentation updates for the release
   - Review and approve all PRs

2. **Quality Checks**
   - Run full documentation build
   - Verify all links work
   - Check all diagrams render
   - Validate examples

3. **Version-Specific Updates**
   - Update version numbers in examples
   - Update "What's New" or changelog
   - Update compatibility matrices

### Step 2: Version Tagging

```bash
# Tag the repository
git tag -a v1.0-docs -m "Documentation for OVN-Kubernetes v1.0"
git push origin v1.0-docs
```

### Step 3: Documentation Deployment

```bash
# For first version (1.0)
./docs/scripts/deploy-version.sh 1.0 latest stable

# For subsequent versions (1.1)
./docs/scripts/deploy-version.sh 1.1 latest

# For major versions (2.0)
./docs/scripts/deploy-version.sh 2.0 latest stable
```

### Step 4: Verification

1. **Check Deployment**
   ```bash
   ./docs/scripts/verify-deployment.sh https://ovn-org.github.io/ovn-kubernetes/1.0/
   ```

2. **Verify Version Switcher**
   - Open documentation in browser
   - Check version switcher shows all versions
   - Verify switching between versions works

3. **Verify Aliases**
   ```bash
   curl -I https://ovn-org.github.io/ovn-kubernetes/latest/
   curl -I https://ovn-org.github.io/ovn-kubernetes/stable/
   ```

### Step 5: Announcement

- Update README.md with new version
- Announce in release notes
- Update social media/blog

---

## Version Lifecycle

### Lifecycle States

```
┌──────────────┐
│  Development │  (dev branch, unstable)
└──────┬───────┘
       │ Release
       ▼
┌──────────────┐
│    Latest    │  (newly released, may have issues)
└──────┬───────┘
       │ Stabilization (1-2 months)
       ▼
┌──────────────┐
│    Stable    │  (production-ready, recommended)
└──────┬───────┘
       │ New major version
       ▼
┌──────────────┐
│  Maintained  │  (receives security/critical updates only)
└──────┬───────┘
       │ End of life
       ▼
┌──────────────┐
│   Archived   │  (read-only, no updates)
└──────────────┘
```

### Support Periods

| Version Type | Support Period | Updates |
|--------------|----------------|---------|
| **Latest** | Until next release | All updates |
| **Stable** | Until next major version | Security + critical fixes |
| **Maintained** | 6 months after superseded | Security fixes only |
| **Archived** | Indefinite | None (read-only) |

### Example Timeline

```
v1.0 Released (Jan 2026)
  ├─ Latest (Jan 2026)
  ├─ Stable (Mar 2026)
  └─ Maintained (Jul 2026) after v2.0 release

v1.1 Released (Apr 2026)
  ├─ Latest (Apr 2026)
  └─ Stable (Jun 2026)

v2.0 Released (Jul 2026)
  ├─ Latest (Jul 2026)
  ├─ Stable (Sep 2026)
  └─ v1.x moves to Maintained status
```

---

## Deprecation Policy

### Deprecation Notice Period

**Minimum 6 months** notice before removing a documentation version.

### Deprecation Process

1. **Announcement** (T-6 months)
   - Add deprecation notice to version
   - Update version switcher with warning
   - Announce in release notes

2. **Warning Period** (T-3 months)
   - Prominent banner on deprecated version pages
   - Redirect users to newer version
   - Update all references

3. **Archive** (T-0)
   - Mark as archived (read-only)
   - No longer actively maintained
   - May be removed from version switcher
   - Still accessible via direct URL

### Deprecation Criteria

A version may be deprecated when:
- Corresponding software version is end-of-life
- Version has critical security issues
- Version is 2+ major versions behind
- Very low usage (< 1% of traffic)

### Example Deprecation Notice

```markdown
> **⚠️ DEPRECATED**: This documentation is for OVN-Kubernetes v1.0, which reached
> end-of-life on January 1, 2027. Please upgrade to v2.0 or later.
>
> [View v2.0 Documentation →](../2.0/)
```

---

## Maintenance Guidelines

### Regular Updates

| Frequency | Tasks |
|-----------|-------|
| **Weekly** | Update dev version from main branch |
| **Per Release** | Create new version, update aliases |
| **Monthly** | Review version usage, update stable if needed |
| **Quarterly** | Review deprecation candidates, archive old versions |

### Update Types by Version State

#### Development (`dev`)
- Continuous updates from main branch
- May contain unreleased features
- Build warnings acceptable

#### Latest
- Bug fixes within 24 hours
- Content updates as needed
- High priority for corrections

#### Stable
- Security fixes only
- Critical bug fixes
- No feature additions

#### Maintained
- Security fixes only
- Only if critical

#### Archived
- No updates
- Read-only access

### Cross-Version Updates

Some updates may need to be applied to multiple versions:

**Apply to ALL versions**:
- Security advisories
- Critical bug fixes
- Broken link corrections

**Apply to Latest + Stable only**:
- Minor corrections
- Diagram improvements
- Example updates

**Latest only**:
- New features
- API changes
- Architecture updates

---

## Implementation with Mike

### Configuration

**File**: `mkdocs.yml`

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

### Common Commands

#### Deploy New Version

```bash
# Deploy with aliases
./docs/scripts/deploy-version.sh 1.0 latest stable

# Deploy without aliases
./docs/scripts/deploy-version.sh 1.1
```

#### List Versions

```bash
./docs/scripts/manage-versions.sh list
```

#### Delete Version

```bash
./docs/scripts/manage-versions.sh delete dev
```

#### Set Default

```bash
./docs/scripts/manage-versions.sh set-default 1.0
```

#### Change Version Title

```bash
./docs/scripts/manage-versions.sh retitle 1.0 "Version 1.0 (Stable)"
```

#### Serve Locally

```bash
./docs/scripts/manage-versions.sh serve
```

### Version Switcher

Mike automatically adds a version switcher to the documentation:

**Location**: Top right corner (Material theme)

**Features**:
- Shows all deployed versions
- Indicates default version
- Shows version aliases
- Maintains user's current page when switching

---

## Best Practices

### DO

✅ **Tag releases in git** for version correlation
✅ **Test locally** before deploying (`mike serve`)
✅ **Update aliases** when releasing
✅ **Announce version changes** in release notes
✅ **Monitor version usage** to guide deprecation
✅ **Keep stable version stable** (minimal changes)
✅ **Document breaking changes** prominently

### DON'T

❌ **Don't skip version numbers** (confuses users)
❌ **Don't delete versions without warning** (breaks links)
❌ **Don't make breaking changes** to stable versions
❌ **Don't deploy untested versions** to production
❌ **Don't change URL structure** (breaks bookmarks)
❌ **Don't forget to update dev** from main regularly

---

## Troubleshooting

### Version Not Showing in Switcher

**Cause**: Deployment failed or mike configuration issue

**Solution**:
```bash
# Check deployed versions
./docs/scripts/manage-versions.sh list

# Re-deploy if missing
./docs/scripts/deploy-version.sh X.Y latest
```

### Wrong Default Version

**Cause**: Default not set or set incorrectly

**Solution**:
```bash
# Set correct default
./docs/scripts/manage-versions.sh set-default latest
```

### Version Shows Old Content

**Cause**: Cached content or deployment issue

**Solution**:
```bash
# Re-deploy version
./docs/scripts/deploy-version.sh X.Y

# Wait for GitHub Pages CDN (5-10 minutes)
# Clear browser cache (Ctrl+Shift+R)
```

### Broken Links After Version Deployment

**Cause**: Version-specific URLs or internal links

**Solution**:
- Use relative links in documentation
- Avoid hardcoding version numbers in URLs
- Test links before deployment

---

## Future Enhancements

Potential improvements for the versioning system:

1. **Automated dev builds** from CI/CD on main branch
2. **Version comparison tool** to see differences between versions
3. **Analytics integration** to track version usage
4. **Automatic deprecation warnings** based on dates
5. **Version-specific search** (search within version)

---

## References

- **Mike Documentation**: https://github.com/jimporter/mike
- **MkDocs Material Versioning**: https://squidfunk.github.io/mkdocs-material/setup/setting-up-versioning/
- **Semantic Versioning**: https://semver.org/

---

## Change Log

| Version | Date | Changes |
|---------|------|---------|
| 1.0 | 2026-04-22 | Initial versioning strategy document |

---

**Document Created**: April 22, 2026
**Author**: Documentation Team with Claude Code
**Status**: Active
**Review Schedule**: Quarterly

---

**End of Versioning Strategy**
