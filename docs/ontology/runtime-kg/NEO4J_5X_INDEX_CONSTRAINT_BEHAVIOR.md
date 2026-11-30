# Neo4j 5.x Index and Constraint Behavior

**Document Purpose:** Explain Neo4j 5.x index/constraint relationship and how it affects the OVN-Kubernetes Runtime Knowledge Graph loader.

**Target Audience:** Developers and operators deploying the runtime knowledge graph

**Last Updated:** 2026-05-07

---

## Overview

Neo4j 5.x introduced important changes to how indexes and unique constraints interact. Understanding this behavior is critical when loading schema files containing UNIQUE constraints.

---

## Key Concepts

### What is a UNIQUE Constraint?

A UNIQUE constraint ensures that a property (or combination of properties) is unique across all nodes with a specific label.

**Example:**
```cypher
CREATE CONSTRAINT pod_unique IF NOT EXISTS
FOR (p:Pod) REQUIRE (p.namespace, p.name) IS UNIQUE;
```

This guarantees no two Pod nodes can have the same `(namespace, name)` combination.

### What is an Index?

An index improves query performance by creating a lookup structure for specific properties.

**Example:**
```cypher
CREATE INDEX pod_namespace IF NOT EXISTS
FOR (p:Pod) ON (p.namespace);
```

This makes queries filtering by `namespace` much faster.

---

## Neo4j 5.x Behavior Change

### The Core Issue

In **Neo4j 5.x**, creating a UNIQUE constraint **automatically creates a backing index** on the constrained property(ies).

This means:
- UNIQUE constraint → implicitly creates an index
- You cannot have both a regular index and a UNIQUE constraint on the same property
- Attempting to create a constraint when an index exists → **ERROR**

### Error Message

```
Neo.ClientError.Schema.IndexAlreadyExists
{message: There already exists an index (:LogicalSwitch {uuid}).
 A constraint cannot be created until the index has been dropped.}
```

### Why This Matters

If you:
1. Create a regular index: `CREATE INDEX ls_uuid FOR (ls:LogicalSwitch) ON (ls.uuid)`
2. Then try to create a constraint: `CREATE CONSTRAINT ... FOR (ls:LogicalSwitch) REQUIRE ls.uuid IS UNIQUE`

**Result:** The constraint creation **fails** because the index already exists.

---

## Impact on Runtime Knowledge Graph

### The Problem

The `load_to_neo4j.py` script has two phases:

**Phase 1: Auto-create Indexes** (for performance)
```python
def create_indexes(self):
    indexes = [
        "CREATE INDEX ls_uuid IF NOT EXISTS FOR (ls:LogicalSwitch) ON (ls.uuid)",
        "CREATE INDEX lsp_uuid IF NOT EXISTS FOR (lsp:LogicalSwitchPort) ON (lsp.uuid)",
        # ... 12 total indexes
    ]
```

**Phase 2: Load Cypher File**
```python
def load_cypher_file(self, file_path):
    # Reads and executes statements from file
```

### Conflict Scenario

When loading a **schema file** from `import_ontology_schema.py`:

```cypher
// neo4j_schema.cql contains:
CREATE CONSTRAINT logicalswitch_uuid_unique IF NOT EXISTS
FOR (ls:LogicalSwitch) REQUIRE ls.uuid IS UNIQUE;
```

**What happens:**
1. Phase 1: Creates `ls_uuid` index on `LogicalSwitch.uuid` ✅
2. Phase 2: Tries to create unique constraint on `LogicalSwitch.uuid` ❌
3. **Error:** "index already exists"

**Result:** 3 out of 4 constraints failed in our integration test.

---

## The Solution

### Implemented Fix

Added `--skip-auto-indexes` flag to `load_to_neo4j.py`:

```bash
# For schema files (with UNIQUE constraints)
python3 load_to_neo4j.py \
  --input neo4j_schema.cql \
  --skip-auto-indexes

# For data files (use auto-indexes for performance)
python3 load_to_neo4j.py \
  --input runtime_data.cql
```

### How It Works

**With `--skip-auto-indexes`:**
1. Phase 1: **SKIPPED** - no indexes created
2. Phase 2: Load schema file
3. Constraints create their own backing indexes ✅

**Without `--skip-auto-indexes` (default):**
1. Phase 1: Create 12 indexes for performance
2. Phase 2: Load data file
3. Indexes improve query speed ✅

### Code Changes

**1. Added CLI argument:**
```python
parser.add_argument(
    '--skip-auto-indexes',
    action='store_true',
    help='Skip automatic index creation (use when loading schema files with UNIQUE constraints). '
         'In Neo4j 5.x, UNIQUE constraints implicitly create indexes, so pre-creating regular '
         'indexes will cause constraint creation to fail.'
)
```

**2. Made index creation conditional:**
```python
if not args.skip_auto_indexes:
    loader.create_indexes()
else:
    logger.info("Skipping automatic index creation (--skip-auto-indexes specified)")
    logger.info("Note: Schema file should define its own constraints/indexes")
```

**3. Updated method documentation:**
```python
def load_cypher_file(self, file_path, create_indexes=True):
    """
    Note on Neo4j 5.x Index/Constraint Behavior:
        In Neo4j 5.x, creating a UNIQUE constraint automatically creates a backing index.
        If a regular index already exists on a property, attempting to create a unique
        constraint on that same property will fail.

        Therefore:
        - Use create_indexes=True (default) for runtime data files
        - Use create_indexes=False for schema files containing UNIQUE constraints
    """
```

---

## Best Practices

### When to Use `--skip-auto-indexes`

✅ **USE** when loading:
- Schema files generated by `import_ontology_schema.py`
- Any `.cql` file containing `CREATE CONSTRAINT ... REQUIRE ... IS UNIQUE`
- Files designed to define database schema

❌ **DON'T USE** when loading:
- Runtime data files from `parse_must_gather.py`
- Files containing only `CREATE` statements for nodes/relationships
- Files where you want automatic index creation for performance

### Loading Order

**Correct workflow:**

```bash
# Step 1: Load schema (defines constraints and indexes)
python3 load_to_neo4j.py \
  --input neo4j_schema.cql \
  --skip-auto-indexes

# Step 2: Load runtime data (uses indexes created by constraints)
python3 load_to_neo4j.py \
  --input runtime_data.cql
```

**Why this order?**
- Constraints ensure data integrity during load
- Indexes (from constraints) improve load performance
- Violations are detected immediately

---

## Verification

### Check Constraints

```cypher
SHOW CONSTRAINTS
```

**Expected output:**
```
name                                | type        | labelsOrTypes       | properties
logicalswitch_uuid_unique           | UNIQUENESS  | [LogicalSwitch]     | [uuid]
logicalswitchport_uuid_unique       | UNIQUENESS  | [LogicalSwitchPort] | [uuid]
logicalrouter_uuid_unique           | UNIQUENESS  | [LogicalRouter]     | [uuid]
logicalrouterport_uuid_unique       | UNIQUENESS  | [LogicalRouterPort] | [uuid]
```

### Check Indexes

```cypher
SHOW INDEXES
```

**Expected output includes:**
```
name                                | type   | labelsOrTypes       | properties
logicalswitch_uuid_unique           | RANGE  | [LogicalSwitch]     | [uuid]     (from constraint)
logicalswitchport_uuid_unique       | RANGE  | [LogicalSwitchPort] | [uuid]     (from constraint)
pod_namespace                       | RANGE  | [Pod]               | [namespace] (from auto-create)
service_name_ns                     | RANGE  | [Service]           | [namespace, name] (from auto-create)
```

Notice: Constraint indexes and auto-created indexes coexist peacefully on **different properties**.

---

## Common Errors and Solutions

### Error 1: Index Already Exists

**Error:**
```
Neo.ClientError.Schema.IndexAlreadyExists
{message: There already exists an index (:LogicalSwitch {uuid}).
 A constraint cannot be created until the index has been dropped.}
```

**Cause:** Loaded schema file without `--skip-auto-indexes`

**Solution:**
```bash
# Option 1: Drop all indexes first
cypher-shell -u neo4j -p password "CALL apoc.schema.assert({},{},true)"

# Option 2: Clear database and reload with correct flag
python3 load_to_neo4j.py --input schema.cql --clear-first --skip-auto-indexes
```

### Error 2: Constraint Not Created

**Symptom:** Query results show index but no constraint

**Verification:**
```cypher
SHOW INDEXES
SHOW CONSTRAINTS
```

**Cause:** Schema loaded with auto-indexes enabled

**Solution:** Reload schema with `--skip-auto-indexes`

---

## Performance Impact

### With Constraints (Recommended)

**Pros:**
- Data integrity enforced
- Automatic index creation
- Faster queries

**Cons:**
- Slightly slower inserts (constraint checking)

### With Indexes Only

**Pros:**
- Faster inserts (no constraint checking)

**Cons:**
- No data integrity enforcement
- Duplicates possible

**Recommendation:** Use constraints for production deployments.

---

## Neo4j Version Compatibility

| Neo4j Version | Constraint Behavior | Our Support |
|---------------|---------------------|-------------|
| 4.x | Constraints don't auto-create indexes | Not tested |
| 5.0 - 5.13 | Constraints auto-create indexes | ✅ Supported |
| 5.14+ | Constraints auto-create indexes | ✅ Tested |
| 5.26 | Constraints auto-create indexes | ✅ Verified |

**Note:** Our implementation is designed for Neo4j 5.x. Compatibility with 4.x is unknown.

---

## References

### Official Documentation

- **Neo4j 5 Constraints:** https://neo4j.com/docs/cypher-manual/5/constraints/
- **Neo4j 5 Indexes:** https://neo4j.com/docs/cypher-manual/5/indexes/
- **Schema Changes in Neo4j 5:** https://neo4j.com/docs/upgrade-migration-guide/current/version-5/

### Our Documentation

- `loader/load_to_neo4j.py` - Implementation with comments
- `loader/README.md` - Usage guide
- `DEPLOYMENT_GUIDE.md` - Step-by-step deployment
- `INTEGRATION_TEST_REPORT.md` - Test results

---

## FAQ

**Q: Why not always skip auto-indexes?**

A: Auto-indexes provide performance benefits for data files that don't define constraints. We only skip them when loading schema files.

**Q: Can I create indexes after constraints?**

A: Yes! Constraints create indexes on the constrained properties, but you can add additional indexes on other properties.

**Q: What if my schema has both constraints and regular indexes?**

A: That's fine! The conflict only occurs when trying to create both on the **same property**.

**Q: Will this work with Neo4j 4.x?**

A: Unknown - not tested. Neo4j 4.x had different constraint/index behavior.

**Q: Can I use this with Neo4j Aura (cloud)?**

A: Yes! The `--skip-auto-indexes` flag works with any Neo4j 5.x instance, cloud or self-hosted.

---

## Summary

**Key Takeaway:** In Neo4j 5.x, UNIQUE constraints automatically create backing indexes. When loading schema files, use `--skip-auto-indexes` to prevent regular indexes from blocking constraint creation.

**Quick Reference:**
```bash
# Schema files
python3 load_to_neo4j.py --input schema.cql --skip-auto-indexes

# Data files
python3 load_to_neo4j.py --input data.cql
```

**Remember:** This is a Neo4j 5.x behavior, not a bug in our code!
