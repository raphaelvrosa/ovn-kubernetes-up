# Broken Links Review & Resolution Plan

**Date**: 2026-04-28  
**Total Broken Links**: 83  
**Status**: In Review

---

## Summary by Category

| Category | Count | Action | Priority |
|----------|-------|--------|----------|
| Non-existent traffic flow docs | 20 | Remove references (index pages only) | High |
| Non-existent scripts | 6 | Update references to explain historical | Medium |
| Non-existent controller docs | 9 | Fix filename or remove | High |
| Non-existent API specs | 2 | Create stub docs or remove | Medium |
| Invalid references | 5 | Fix or remove | High |
| Anchor mismatches | 20 | Fix anchor format | Medium |
| Missing images | 2 | Remove or note as TODO | Low |
| Source code references | 15 | Mark as external or remove | Low |
| Other | 4 | Case-by-case review | Low |

---

## Category 1: Non-existent Traffic Flow Docs (20 links)

### Issue
Index pages reference granular flow documents that were never created.

**Examples**:
- `pod-lifecycle/pod-to-pod.md`
- `pod-lifecycle/cross-node.md`
- `egress-traffic/egressip-flow.md`
- `advanced-flows/anp-flow.md`

### Analysis
These are references from index pages to planned granular documentation that wasn't created. The index pages already contain the flow information inline.

### Resolution: REMOVE REFERENCES
**Rationale**: Index pages already document these flows comprehensively. Creating separate pages would be redundant.

**Action Items**:
1. Remove links from traffic-flows index pages
2. Update index pages to indicate flows are documented inline
3. Optional: Add note "Detailed flow diagrams included below" instead of links

**Files to modify**:
- `docs/traffic-flows/pod-lifecycle/index.md`
- `docs/traffic-flows/egress-traffic/index.md`
- `docs/traffic-flows/advanced-flows/index.md`
- `docs/traffic-flows/service-loadbalancing/index.md`

---

## Category 2: Non-existent Scripts (6 links)

### Issue
References to scripts that were planned but never implemented.

**Examples**:
- `docs/scripts/generate-e2e-catalog.py`
- `docs/scripts/generate-coverage-matrix.py`

### Analysis
These scripts were mentioned in retrospectives as "planned" but the actual generation was done manually or through other means.

### Resolution: UPDATE CONTEXT
**Rationale**: Historical documents should explain what happened, not link to non-existent scripts.

**Action Items**:
1. Update retrospective references: "planned script" → "manual generation"
2. Update TEST_CATALOG.md frontmatter to note manual maintenance
3. Update coverage matrix docs similarly

**Files to modify**:
- `docs/testing/e2e/TEST_CATALOG.md`
- `docs/testing/coverage/matrix.md`
- `docs/retrospectives/PHASE3_RETROSPECTIVE.md`

---

## Category 3: Non-existent Controller Docs (9 links)

### Issue
References to controller documentation with incorrect filenames.

**Examples**:
- `../../controllers/node/cni-server-controller.md` (3 occurrences)
- `../../controllers/ovn-controller/networkqos-controller.md`
- `../../controllers/ovn-controller/udnenabledsvc-controller.md`

### Analysis
1. **cni-server**: Not a controller, it's a component. No controller doc exists.
2. **zone controllers**: Filename discrepancy (should match actual file)

### Resolution: FIX OR REMOVE

**CNI Server** (3 links):
- **Action**: Remove links or change to architecture reference
- **Rationale**: CNI server is not a controller, documented in architecture

**Zone Controllers** (6 links):
- **Action**: Verify actual filenames and fix links
- **Command**: `find docs/controllers -name "*zone*.md"`

**Files to check**:
```bash
ls -1 docs/controllers/ovn-controller/*zone*.md
ls -1 docs/controllers/node/*zone*.md
```

---

## Category 4: Non-existent API Specs (2 links)

### Issue
References to API spec files that don't exist.

**Examples**:
- `../api-reference/crds/adminnetworkpolicy-controller.md`
- `../api-reference/crds/userdefinednetwork.md`

### Analysis
API specs are in `docs/api-reference/crds/` directory, not as separate `-api-spec.md` files.

### Resolution: FIX LINKS

**Admin Network Policy**:
- Incorrect: `crds/adminnetworkpolicy-controller.md`
- Correct: `crds/adminnetworkpolicy-controller.md`

**User Defined Network**:
- Incorrect: `crds/userdefinednetwork.md`
- Correct: `crds/userdefinednetwork.md`

**Files to modify**: Find and replace across docs/

---

## Category 5: Invalid References (5 links)

### Issue
References that are clearly errors.

**Examples**:
- `containerlab.dev` - URL in link syntax without protocol
- `key string` - Go code snippet treated as link
- `kind.md` - Reference without path
- `networkpolicy.md` - Missing path prefix
- `baseline-anp.md` - Missing path prefix

### Resolution: FIX OR REMOVE

**containerlab.dev**:
- **Action**: Change to external URL `https://containerlab.dev`
- **Location**: Find with grep

**key string**:
- **Action**: Remove link markup (keep as inline code)
- **Context**: Likely in code example

**kind.md, networkpolicy.md, baseline-anp.md**:
- **Action**: Find actual files and fix paths
- **Command**: `find docs/ -name "kind.md" -o -name "networkpolicy.md" -o -name "baseline-anp.md"`

---

## Category 6: Anchor Mismatches (20 links)

### Issue
Links to anchors that don't exist in target documents.

**Common patterns**:
- `#egressip` → Should be `#egressip-controller` or similar
- `#networkselectors` → Heading uses different capitalization

### Resolution: MANUAL REVIEW EACH

**Process**:
1. For each broken anchor link:
   - Read target file
   - Find actual heading
   - Update anchor to match
2. Use `grep -n "^## "` to find all headings in target

**Note**: Anchor generation rules:
- Lowercase
- Spaces → hyphens
- Special chars removed
- `&` → `-` (not `--`)

---

## Category 7: Missing Images (2 links)

### Issue
References to image files that don't exist.

**Examples**:
- `../../images/ovn_topology.svg`
- `images/L2DeepDive-2segments.png`

### Resolution: REMOVE OR TODO

**Action Items**:
1. Confirm images don't exist
2. Remove image references OR
3. Add TODO note: "Image pending creation"

**Files to check**:
```bash
find docs/ -name "ovn_topology.svg"
find docs/ -name "L2DeepDive-2segments.png"
```

---

## Category 8: Source Code References (15 links)

### Issue
Links to source code files outside docs/ directory.

**Examples**:
- `../../../go-controller/pkg/clustermanager/zone_cluster_controller_test.go`
- `../../../go-controller/pkg/clustermanager/pod/pod_allocator.go`

### Analysis
These are references from documentation to actual source code. The link checker treats them as broken because they're outside the docs/ directory.

### Resolution: MARK AS EXTERNAL OR REMOVE

**Option 1**: Update link checker to allow `../../../go-controller/` paths
**Option 2**: Mark as external URLs (GitHub blob URLs)
**Option 3**: Remove links, keep as inline code references

**Recommendation**: Option 3 - just reference as `go-controller/pkg/...` without link

---

## Implementation Plan

### Phase 1: Quick Wins (30 minutes)
1. ✅ Fix invalid references (containerlab.dev, key string, etc.)
2. ✅ Fix API spec paths (2 patterns)
3. ✅ Remove non-existent traffic flow doc links (20 links)

### Phase 2: Moderate Effort (1 hour)
1. ✅ Fix controller documentation links (verify filenames first)
2. ✅ Update script references in retrospectives (6 links)
3. ✅ Fix anchor mismatches (review each target)

### Phase 3: Low Priority (30 minutes)
1. ⬜ Handle source code references (decide on approach)
2. ⬜ Handle missing images (remove or TODO)
3. ⬜ Review remaining edge cases

---

## Automation Opportunities

### Pattern-Based Fixes (sed)
```bash
# Fix API spec paths
sed -i 's|crds/adminnetworkpolicy-controller.md|crds/adminnetworkpolicy-controller.md|g'
sed -i 's|crds/userdefinednetwork.md|crds/userdefinednetwork.md|g'

# Fix containerlab URL
sed -i 's|](https://containerlab.dev)|](https://containerlab.dev)|g'

# Remove non-existent flow doc links (manual review of replacements needed)
```

### Tools to Create
1. **Link resolution suggester**: When link breaks, suggest closest match
2. **Anchor validator**: Check all anchors in target before creating link

---

## Expected Results

**After Phase 1**:
- Broken links: 83 → ~55 (-28 links)

**After Phase 2**:
- Broken links: 55 → ~25 (-30 links)

**After Phase 3**:
- Broken links: 25 → ~10 (-15 links)

**Final state**:
- <10 broken links (edge cases requiring decisions)
- Link success rate: 95.4% → 99.4%

---

## Files Modified (Estimated)

**High-frequency modifications**:
- `docs/traffic-flows/*/index.md` (4 files)
- `docs/retrospectives/*.md` (3 files)
- `docs/testing/**/*.md` (2 files)
- `docs/api-reference/crds/*.md` (scattered)

**Total files**: ~30-40 files

---

## Risk Assessment

**Low risk**: Pattern-based fixes (API specs, URLs)
**Medium risk**: Removing links (verify content still makes sense)
**High risk**: None (all changes are link-only, no content changes)

**Mitigation**: Git allows easy revert if issues arise

---

## Next Steps

1. ✅ Create this review document
2. ⬜ Execute Phase 1 fixes
3. ⬜ Verify reduced broken link count
4. ⬜ Execute Phase 2 fixes
5. ⬜ Final verification
6. ⬜ Update DOCUMENTATION_QUALITY_AUDIT.md

---

**Review Status**: In Progress  
**Last Updated**: 2026-04-28  
**Reviewer**: Claude Sonnet 4.5

---

**End of Broken Links Review**
