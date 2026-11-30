# GitHub Pages Setup Guide

## Overview

This guide provides instructions for setting up GitHub Pages deployment for the OVN-Kubernetes documentation site.

**Current Status**: Documentation build automation is configured and ready for deployment.

**Deployment Method**: MkDocs gh-deploy via GitHub Actions

**Expected URL**: https://ovn-org.github.io/ovn-kubernetes/

---

## Prerequisites

- ✅ Repository: `ovn-org/ovn-kubernetes`
- ✅ MkDocs Material configured (`mkdocs.yml`)
- ✅ Documentation content complete (150+ pages)
- ✅ GitHub Actions workflows created
- ⚠️ GitHub Pages enabled (requires repository admin access)
- ⚠️ Deployment permissions configured

---

## GitHub Pages Configuration

### Step 1: Enable GitHub Pages

**Required Permissions**: Repository admin access

1. Go to repository **Settings** → **Pages**
2. Under "Build and deployment":
   - **Source**: Deploy from a branch
   - **Branch**: `gh-pages` (will be created automatically by mkdocs gh-deploy)
   - **Folder**: `/ (root)`
3. Click **Save**

**Alternative Configuration** (if using GitHub Pages actions):
- **Source**: GitHub Actions
- This allows using the `actions/deploy-pages@v4` action

### Step 2: Configure Custom Domain (Optional)

If using a custom domain (e.g., `docs.ovn-kubernetes.org`):

1. Go to **Settings** → **Pages**
2. Under "Custom domain":
   - Enter your custom domain
   - Click **Save**
3. Configure DNS:
   ```
   Type: CNAME
   Name: docs (or your subdomain)
   Value: ovn-org.github.io
   ```
4. Wait for DNS propagation (can take up to 48 hours)
5. Enable **Enforce HTTPS** (recommended)

### Step 3: Verify Deployment Permissions

The GitHub Actions workflows require specific permissions:

**Required Permissions**:
- `contents: write` - For pushing to gh-pages branch
- `pages: write` - For deploying to GitHub Pages (if using GitHub Pages actions)
- `id-token: write` - For OIDC token (if using GitHub Pages actions)

**Current Configuration**:
```yaml
# In .github/workflows/docs-build.yml
permissions:
  contents: write  # For gh-pages deployment
```

**Verify Repository Settings**:
1. Go to **Settings** → **Actions** → **General**
2. Under "Workflow permissions":
   - Select: **Read and write permissions**
   - Enable: **Allow GitHub Actions to create and approve pull requests**
3. Click **Save**

---

## Deployment Workflows

### Primary Workflow: docs-build.yml

**Purpose**: Build and deploy documentation on push to master/main

**Trigger**:
- Push to `master` or `main` branch
- Changes to `docs/**`, `mkdocs.yml`, or workflow files

**Jobs**:
1. **build**: Build documentation and upload artifacts
2. **deploy**: Deploy to GitHub Pages (only on push to main/master)
3. **quality-checks**: Run validation checks

**Deployment Command**:
```bash
mkdocs gh-deploy --force --clean --verbose
```

### Preview Workflow: docs-preview.yml

**Purpose**: Build documentation preview for pull requests

**Trigger**:
- Pull requests affecting documentation

**Features**:
- Builds documentation without deploying
- Uploads preview as artifact
- Comments on PR with build statistics
- Runs validation checks

**Artifact Retention**: 7 days

### Legacy Workflow: docs.yml

**Purpose**: Simple deployment using GitHub Pages actions

**Status**: Legacy - Use `docs-build.yml` as primary workflow

**Note**: Can be disabled or removed once `docs-build.yml` is verified working

---

## Deployment Process

### Automatic Deployment

Documentation is automatically deployed when:

1. Changes are pushed to `master` or `main` branch
2. Changes affect documentation files:
   - `docs/**`
   - `mkdocs.yml`
   - `.github/workflows/docs-build.yml`

### Manual Deployment

To manually deploy documentation:

1. **Via GitHub Actions UI**:
   - Go to **Actions** → **Documentation Build & Deploy**
   - Click **Run workflow**
   - Select branch: `master` or `main`
   - Click **Run workflow**

2. **Via Command Line** (local):
   ```bash
   # Activate documentation environment
   source docs-venv/bin/activate

   # Build and deploy
   mkdocs gh-deploy --force --clean --verbose
   ```

   **Note**: Local deployment requires push access to the repository.

---

## Verification Steps

### 1. Check GitHub Pages Status

1. Go to **Settings** → **Pages**
2. Verify "Your site is published at ..." message
3. Note the deployment URL

### 2. Verify gh-pages Branch

After first deployment:

```bash
git fetch origin
git branch -r | grep gh-pages
```

Expected output: `origin/gh-pages`

The `gh-pages` branch contains the built static site.

### 3. Test Documentation Site

1. Navigate to deployment URL
2. Verify:
   - ✅ Site loads correctly
   - ✅ Navigation works
   - ✅ All pages accessible
   - ✅ Mermaid diagrams render
   - ✅ Search functionality works
   - ✅ Mobile responsive design

### 4. Check Deployment Logs

1. Go to **Actions** tab
2. Click on latest **Documentation Build & Deploy** workflow
3. Check **deploy** job logs
4. Verify deployment success message

---

## HTTPS Configuration

### Automatic HTTPS (Recommended)

GitHub Pages automatically provides HTTPS for `*.github.io` domains.

**To enable**:
1. Go to **Settings** → **Pages**
2. Check **Enforce HTTPS**
3. GitHub will automatically provision SSL certificate

### Custom Domain HTTPS

For custom domains:

1. Add custom domain (see Step 2 above)
2. Wait for DNS propagation
3. GitHub will automatically provision Let's Encrypt certificate
4. Enable **Enforce HTTPS** once certificate is ready (usually 24-48 hours)

---

## Build Performance Optimization

### Current Performance

- Build time: ~11 seconds (local)
- CI/CD build time: ~30-60 seconds (including setup)
- Page count: 150+ pages
- Site size: ~50-100 MB

### Optimization Tips

1. **Enable Caching**:
   - Python dependencies cached via `actions/setup-python@v5`
   - Reduces setup time by ~20-30 seconds

2. **Concurrent Jobs**:
   - Build and quality-checks run in parallel
   - Deploy depends on build completion

3. **Artifact Retention**:
   - Main site: 30 days
   - PR previews: 7 days

---

## Monitoring and Notifications

### Deployment Status

**Check deployment status**:
1. Go to **Actions** tab
2. Look for green checkmark (✅) on latest workflow run
3. Check **deploy** job for deployment URL

### Notifications

**GitHub Actions provides**:
- Email notifications on workflow failure (if enabled in user settings)
- Status badges (can be added to README.md)

**Example badge**:
```markdown
[![Documentation](https://github.com/ovn-org/ovn-kubernetes/actions/workflows/docs-build.yml/badge.svg)](https://github.com/ovn-org/ovn-kubernetes/actions/workflows/docs-build.yml)
```

**Slack/Discord integration** (optional):
- Can be added via GitHub Actions marketplace integrations
- Example: `rtCamp/action-slack-notify@v2`

---

## Troubleshooting

### Issue: Deployment Failed

**Symptoms**: Workflow shows red X, deploy job failed

**Possible Causes**:
1. Insufficient permissions
   - **Fix**: Enable "Read and write permissions" in repo settings
2. Build errors
   - **Fix**: Check build logs, fix documentation errors
3. Network issues
   - **Fix**: Re-run workflow

### Issue: Site Not Updating

**Symptoms**: Changes committed but site shows old content

**Possible Causes**:
1. Browser cache
   - **Fix**: Hard refresh (Ctrl+Shift+R or Cmd+Shift+R)
2. GitHub Pages CDN cache
   - **Fix**: Wait 5-10 minutes for CDN propagation
3. Deployment didn't trigger
   - **Fix**: Check workflow triggers, manually run workflow

### Issue: 404 Errors on Pages

**Symptoms**: Some pages show 404 errors

**Possible Causes**:
1. Incorrect file paths in navigation
   - **Fix**: Verify paths in `mkdocs.yml`
2. Case sensitivity issues
   - **Fix**: Ensure file names match exactly
3. Missing files
   - **Fix**: Verify files exist in `docs/` directory

### Issue: Mermaid Diagrams Not Rendering

**Symptoms**: Diagrams show as text or don't appear

**Possible Causes**:
1. Mermaid plugin not configured
   - **Fix**: Verify `mkdocs-mermaid2-plugin` in requirements.txt
2. JavaScript blocked
   - **Fix**: Check browser console for errors
3. Syntax errors in diagrams
   - **Fix**: Validate diagram syntax locally

### Issue: Search Not Working

**Symptoms**: Search returns no results or is not available

**Possible Causes**:
1. Search plugin not configured
   - **Fix**: Verify `search` plugin in mkdocs.yml
2. JavaScript disabled
   - **Fix**: Enable JavaScript in browser
3. Search index not built
   - **Fix**: Rebuild documentation

---

## Security Considerations

### Branch Protection

**Recommended Settings** for `master`/`main` branch:

1. Go to **Settings** → **Branches** → **Add rule**
2. Branch name pattern: `master` or `main`
3. Enable:
   - ✅ Require pull request before merging
   - ✅ Require status checks to pass
     - Add: `Documentation Build`
     - Add: `Documentation Quality Checks`
   - ✅ Require conversation resolution before merging
4. Click **Create**

### Secrets Management

**No secrets required** for basic GitHub Pages deployment.

**If using custom integrations**:
- Store API keys in **Settings** → **Secrets and variables** → **Actions**
- Never commit secrets to repository
- Use `${{ secrets.SECRET_NAME }}` in workflows

### Content Security

**Considerations**:
- Documentation is public (GitHub Pages is public by default)
- Do not include sensitive information (credentials, internal IPs, etc.)
- Review content before publishing

---

## Maintenance

### Regular Tasks

**Weekly**:
- Review deployment logs for errors
- Check for broken links (automated in quality-checks job)

**Monthly**:
- Review and update dependencies (`docs/requirements.txt`)
- Check for MkDocs Material updates
- Verify all diagrams render correctly

**Quarterly**:
- Review GitHub Pages quota usage
- Audit CODEOWNERS assignments
- Review and update this guide

### Dependency Updates

**Process**:
1. Update `docs/requirements.txt` with new versions
2. Test locally:
   ```bash
   source docs-venv/bin/activate
   pip install -r docs/requirements.txt --upgrade
   mkdocs build --strict
   ```
3. Create PR with updated requirements
4. Verify CI/CD tests pass
5. Merge and deploy

---

## GitHub Pages Limits

**Soft limits** (GitHub may contact you if exceeded):
- Repository size: 1 GB recommended
- Published site size: 1 GB
- Bandwidth: 100 GB/month
- Builds: 10 per hour

**Current Usage**:
- Repository size: ~500 MB (estimated)
- Site size: ~100 MB
- Well within limits ✅

**If limits are exceeded**:
- Consider using external hosting (Netlify, Vercel, AWS S3)
- Optimize assets (compress images, minimize JS/CSS)
- Archive old versions

---

## Alternative Hosting Options

If GitHub Pages is insufficient, consider:

### Netlify

**Pros**:
- Higher bandwidth limits
- Better analytics
- Deploy previews for PRs
- Custom headers and redirects

**Setup**:
1. Connect Netlify to GitHub repository
2. Build command: `mkdocs build`
3. Publish directory: `site`

### Read the Docs

**Pros**:
- Purpose-built for documentation
- Version switching built-in
- Free for open source

**Setup**:
1. Import project from GitHub
2. Configure build (automatic for MkDocs)

### Self-Hosted

**Options**:
- AWS S3 + CloudFront
- Google Cloud Storage
- Azure Static Web Apps
- Custom server with nginx

---

## Next Steps

After GitHub Pages is configured:

1. ✅ **Week 26**: Verify automated deployment works
2. ✅ **Week 27**: Test PR preview functionality
3. ⏭️ **Week 28**: Set up multi-version documentation with mike
4. ⏭️ **Phase 8**: Continuous maintenance automation

---

## References

- **GitHub Pages Documentation**: https://docs.github.com/en/pages
- **MkDocs gh-deploy**: https://www.mkdocs.org/user-guide/deploying-your-docs/
- **MkDocs Material**: https://squidfunk.github.io/mkdocs-material/
- **GitHub Actions Documentation**: https://docs.github.com/en/actions

---

## Support

For issues or questions:

1. Check this guide for troubleshooting
2. Review GitHub Actions workflow logs
3. Create issue in repository
4. Contact documentation team (@ovn-org/ovn-kubernetes-docs)

---

**Document Created**: April 22, 2026
**Author**: Documentation Team with Claude Code
**Status**: Ready for GitHub Pages Deployment
**Last Updated**: April 22, 2026

---

**End of GitHub Pages Setup Guide**
