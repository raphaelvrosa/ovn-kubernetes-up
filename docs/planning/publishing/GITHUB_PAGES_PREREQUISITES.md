# GitHub Pages Setup Prerequisites

**For Repository Administrators**

This checklist provides step-by-step instructions for enabling GitHub Pages and configuring the necessary permissions for automated documentation deployment.

**Estimated Time**: 10-15 minutes

---

## Prerequisites Checklist

### Access Requirements

- [ ] Repository admin access to `ovn-org/ovn-kubernetes`
- [ ] GitHub account with appropriate permissions
- [ ] Ability to modify repository settings

---

## Step 1: Enable GitHub Pages

### 1.1 Navigate to Repository Settings

1. Go to https://github.com/ovn-org/ovn-kubernetes
2. Click **Settings** tab (requires admin access)
3. Scroll to **Pages** section in left sidebar
4. Click **Pages**

### 1.2 Configure GitHub Pages Source

**Current URL**: https://github.com/ovn-org/ovn-kubernetes/settings/pages

Configure the following settings:

- **Source**: `Deploy from a branch`
- **Branch**: `gh-pages`
- **Folder**: `/ (root)`

Click **Save**

> **Note**: The `gh-pages` branch will be created automatically by the first deployment. If it doesn't exist yet, that's normal.

### 1.3 Verify Configuration

After saving, you should see:

```
Your site is ready to be published at https://ovn-org.github.io/ovn-kubernetes/
```

Or if already published:

```
Your site is live at https://ovn-org.github.io/ovn-kubernetes/
```

**Checklist**:
- [ ] GitHub Pages enabled
- [ ] Source set to `gh-pages` branch
- [ ] Folder set to `/  (root)`
- [ ] Configuration saved

---

## Step 2: Enable HTTPS (Recommended)

### 2.1 Enforce HTTPS

On the same Pages settings page:

- [x] Check **Enforce HTTPS**

This ensures all traffic to the documentation site uses HTTPS.

> **Note**: HTTPS is automatically provisioned by GitHub Pages for `*.github.io` domains.

**Checklist**:
- [ ] Enforce HTTPS enabled

---

## Step 3: Configure Workflow Permissions

### 3.1 Navigate to Actions Settings

1. Still in **Settings**, scroll to **Actions** in left sidebar
2. Click **Actions** → **General**

**URL**: https://github.com/ovn-org/ovn-kubernetes/settings/actions

### 3.2 Set Workflow Permissions

Scroll to **Workflow permissions** section.

Select:
- ◉ **Read and write permissions**

Enable:
- [x] **Allow GitHub Actions to create and approve pull requests**

Click **Save**

> **Important**: These permissions are required for:
> - Deploying to `gh-pages` branch (write access)
> - Creating PR comments (pull request access)

**Checklist**:
- [ ] Workflow permissions set to "Read and write"
- [ ] "Allow GitHub Actions to create and approve pull requests" enabled
- [ ] Configuration saved

---

## Step 4: Verify Workflows are Enabled

### 4.1 Check Workflow Status

1. Go to **Actions** tab
2. Check that workflows are enabled (not showing disabled message)

If workflows are disabled:
1. Click **I understand my workflows, go ahead and enable them**

### 4.2 Verify Specific Workflows

Click on each workflow to verify it's enabled:
- [ ] **Documentation Build & Deploy** (docs-build.yml)
- [ ] **Documentation PR Preview** (docs-preview.yml)

**Checklist**:
- [ ] GitHub Actions enabled for repository
- [ ] docs-build.yml workflow enabled
- [ ] docs-preview.yml workflow enabled

---

## Step 5: Configure Custom Domain (Optional)

**Skip this step if using default `github.io` domain.**

### 5.1 Add Custom Domain

If you want to use a custom domain (e.g., `docs.ovn-kubernetes.org`):

1. Go back to **Settings** → **Pages**
2. Under **Custom domain**, enter your domain
3. Click **Save**

### 5.2 Configure DNS

Add a CNAME record to your DNS provider:

```
Type: CNAME
Name: docs (or your subdomain)
Value: ovn-org.github.io
```

### 5.3 Wait for DNS Propagation

- DNS propagation can take up to 48 hours
- Once propagated, GitHub will automatically provision SSL certificate
- You can then enable **Enforce HTTPS**

**Checklist (if using custom domain)**:
- [ ] Custom domain added to GitHub Pages
- [ ] CNAME record added to DNS
- [ ] DNS propagation verified (can take up to 48 hours)
- [ ] HTTPS enabled (after SSL cert provisioned)

---

## Step 6: Configure Branch Protection (Recommended)

### 6.1 Protect Master Branch

1. Go to **Settings** → **Branches**
2. Click **Add rule** (or edit existing rule for `master`)

**Branch name pattern**: `master`

Enable:
- [x] **Require pull request before merging**
- [x] **Require status checks to pass before merging**
  - Add status check: `Documentation Build`
  - Add status check: `Documentation Quality Checks`
- [x] **Require conversation resolution before merging**

Click **Create** or **Save changes**

> **Benefit**: Ensures documentation builds successfully before merging.

**Checklist**:
- [ ] Branch protection rule created for `master`
- [ ] Require PR before merging enabled
- [ ] Require status checks enabled
- [ ] Documentation Build added as required check
- [ ] Documentation Quality Checks added as required check

---

## Step 7: Set Up Notifications (Optional)

### 7.1 Email Notifications

GitHub will automatically send email notifications for workflow failures if enabled in your personal settings.

To configure:
1. Click your profile picture → **Settings**
2. Go to **Notifications**
3. Under **Actions**:
   - [x] Send notifications for failed workflows

### 7.2 Slack/Discord Integration (Optional)

For team notifications, you can add webhook integrations:

1. Create a Slack/Discord webhook
2. Add webhook URL to repository secrets
3. Update workflows to send notifications (requires workflow modification)

**Checklist**:
- [ ] Email notifications configured (personal preference)
- [ ] Team notifications configured (if desired)

---

## Step 8: Verification

### 8.1 Trigger First Deployment

The easiest way to verify everything is working is to trigger a deployment:

**Option A: Manual Trigger**
1. Go to **Actions** tab
2. Select **Documentation Build & Deploy** workflow
3. Click **Run workflow**
4. Select branch: `master`
5. Click **Run workflow**

**Option B: Make a Change**
```bash
# Clone repository
git clone https://github.com/ovn-org/ovn-kubernetes.git
cd ovn-kubernetes

# Make a small change
echo "<!-- Test deployment $(date) -->" >> docs/index.md

# Commit and push
git add docs/index.md
git commit -m "docs: test deployment"
git push origin master
```

### 8.2 Monitor Workflow Execution

1. Go to **Actions** tab
2. Click on the running workflow
3. Wait for completion (~3-5 minutes)

Expected result:
- ✅ Build job: Success
- ✅ Deploy job: Success
- ✅ Quality-checks job: Success (or warning)

### 8.3 Verify Site is Live

After workflow completes:

1. Wait 1-2 minutes for GitHub Pages CDN to update
2. Visit: https://ovn-org.github.io/ovn-kubernetes/
3. Verify site loads correctly
4. Check that your change is visible (if you made one)

**Checklist**:
- [ ] Workflow triggered successfully
- [ ] All jobs completed successfully
- [ ] Site accessible at expected URL
- [ ] Content displays correctly

---

## Troubleshooting

### Issue: "GitHub Pages is not enabled"

**Solution**:
1. Verify you have admin access to the repository
2. Re-check Step 1 configuration
3. Ensure `gh-pages` branch will be created (don't create manually)

### Issue: "Deployment failed with permission error"

**Solution**:
1. Verify Step 3 configuration (workflow permissions)
2. Ensure "Read and write permissions" is selected
3. Try re-running the workflow

### Issue: "Site shows 404"

**Solution**:
1. Wait 5-10 minutes for GitHub Pages CDN to propagate
2. Check that `gh-pages` branch exists and has content
3. Verify GitHub Pages is still enabled in settings
4. Clear browser cache (Ctrl+Shift+R)

### Issue: "Custom domain not working"

**Solution**:
1. Verify CNAME record is correct
2. Wait for DNS propagation (up to 48 hours)
3. Use DNS lookup tool to verify: `dig docs.ovn-kubernetes.org`
4. Check GitHub Pages settings shows domain as verified

### Issue: "PR comments not appearing"

**Solution**:
1. Verify Step 3 configuration (PR permissions)
2. Check workflow logs for errors
3. Ensure PR is from same repository (not a fork)

---

## Verification Scripts

After setup, you can use these scripts to verify deployment:

### Verify Build Artifact (Local)
```bash
# After running mkdocs build
./docs/scripts/verify-build-artifact.sh site
```

### Verify Live Deployment
```bash
# After deployment to GitHub Pages
./docs/scripts/verify-deployment.sh https://ovn-org.github.io/ovn-kubernetes/
```

---

## Post-Setup Checklist

After completing all steps:

- [ ] GitHub Pages enabled and configured
- [ ] HTTPS enforced
- [ ] Workflow permissions configured (read/write)
- [ ] Workflows enabled
- [ ] Branch protection configured (recommended)
- [ ] First deployment triggered and successful
- [ ] Site accessible and functional
- [ ] PR preview workflow tested (create a test PR)
- [ ] Notifications configured (optional)

---

## Next Steps

After prerequisites are complete:

1. **Run Test Deployment**: Follow Step 8 to verify deployment works
2. **Execute Testing Plan**: Follow `PHASE7_WEEK27_TESTING_PLAN.md` for comprehensive testing
3. **Configure Week 28**: Proceed with multi-version documentation setup (mike)

---

## Support

If you encounter issues:

1. Review this checklist to ensure all steps completed
2. Check `GITHUB_PAGES_SETUP.md` for detailed troubleshooting
3. Review GitHub Actions workflow logs
4. Check GitHub Pages status: https://www.githubstatus.com/
5. Create issue in repository with error details

---

## Summary

**Total Setup Time**: 10-15 minutes

**Critical Steps**:
1. ✅ Enable GitHub Pages (Step 1)
2. ✅ Configure workflow permissions (Step 3)
3. ✅ Verify first deployment (Step 8)

**Optional Steps**:
- Custom domain (Step 5)
- Branch protection (Step 6)
- Notifications (Step 7)

Once these prerequisites are complete, the CI/CD pipeline will automatically handle all future deployments.

---

**Document Created**: April 22, 2026
**Author**: Documentation Team with Claude Code
**For**: Repository Administrators
**Status**: Ready for Execution

---

**End of Prerequisites Checklist**
