#!/usr/bin/env python3
"""
Sample Manager
==============
Manage must-gather sample collection and organization.

Helps with:
- Downloading must-gather samples
- Organizing samples in standard structure
- Validating sample completeness
- Registering samples in the registry
- Querying sample metadata

Usage:
    # Add a new sample
    python3 sample_manager.py add \
        --path /path/to/must-gather \
        --id sample-011 \
        --name "My test cluster"

    # List all samples
    python3 sample_manager.py list

    # Validate a sample
    python3 sample_manager.py validate --id sample-001

    # Export sample metadata
    python3 sample_manager.py export --id sample-001
"""

import argparse
import json
import logging
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(levelname)s: %(message)s'
)
logger = logging.getLogger(__name__)


class SampleManager:
    """Manage must-gather sample collection."""

    def __init__(self, samples_dir: Path, registry_file: Path):
        """Initialize sample manager."""
        self.samples_dir = samples_dir
        self.registry_file = registry_file

        # Create samples directory if needed
        self.samples_dir.mkdir(parents=True, exist_ok=True)

        # Load registry
        if self.registry_file.exists():
            with open(self.registry_file) as f:
                self.registry = json.load(f)
        else:
            self.registry = {
                "version": "1.0",
                "description": "Registry of must-gather samples",
                "last_updated": datetime.utcnow().isoformat()[:10],
                "samples": [],
                "categories": {},
                "test_suites": {}
            }

    def save_registry(self):
        """Save registry to file."""
        self.registry['last_updated'] = datetime.utcnow().isoformat()[:10]
        with open(self.registry_file, 'w') as f:
            json.dump(self.registry, f, indent=2)
        logger.info(f"Registry saved to {self.registry_file}")

    def add_sample(
        self,
        sample_path: Path,
        sample_id: str,
        name: str,
        description: str = "",
        cluster_version: str = "unknown",
        tags: Optional[List[str]] = None,
        expected_violations: int = 0,
        notes: str = ""
    ) -> bool:
        """Add a new sample to the collection."""
        logger.info(f"Adding sample: {sample_id}")

        # Check if sample already exists
        if self.get_sample(sample_id):
            logger.error(f"Sample {sample_id} already exists in registry")
            return False

        # Validate sample directory
        if not self._validate_sample_dir(sample_path):
            logger.error(f"Invalid must-gather directory: {sample_path}")
            return False

        # Create sample directory in collection
        dest_dir = self.samples_dir / sample_id
        if dest_dir.exists():
            logger.error(f"Sample directory already exists: {dest_dir}")
            return False

        # Copy sample to collection
        logger.info(f"Copying sample to {dest_dir}")
        shutil.copytree(sample_path, dest_dir, symlinks=False)

        # Extract metadata
        metadata = self._extract_metadata(dest_dir)

        # Create registry entry
        entry = {
            "id": sample_id,
            "name": name,
            "description": description,
            "cluster_version": metadata.get('cluster_version', cluster_version),
            "node_count": metadata.get('node_count', 0),
            "collection_date": metadata.get('collection_date', datetime.utcnow().isoformat()[:10]),
            "source": "manual-import",
            "tags": tags or [],
            "expected_violations": expected_violations,
            "notes": notes
        }

        # Add to registry
        self.registry['samples'].append(entry)
        self.save_registry()

        logger.info(f"Sample {sample_id} added successfully")
        return True

    def _validate_sample_dir(self, path: Path) -> bool:
        """Validate that directory is a must-gather sample."""
        if not path.exists():
            logger.error(f"Directory does not exist: {path}")
            return False

        if not path.is_dir():
            logger.error(f"Path is not a directory: {path}")
            return False

        # Check for must-gather markers
        markers = [
            "**/cluster-scoped-resources",
            "**/namespaces",
            "quay-io-*"
        ]

        for marker in markers:
            if list(path.glob(marker)):
                return True

        logger.warning(f"Directory does not appear to be a must-gather (no markers found)")
        return False

    def _extract_metadata(self, sample_dir: Path) -> Dict:
        """Extract metadata from must-gather sample."""
        metadata = {
            'cluster_version': 'unknown',
            'node_count': 0,
            'pod_count': 0,
            'collection_date': 'unknown'
        }

        try:
            # Count nodes
            node_files = list(sample_dir.glob("**/nodes/*.yaml")) + \
                        list(sample_dir.glob("**/nodes.yaml"))
            metadata['node_count'] = len(node_files)

            # Count pods
            pod_files = list(sample_dir.glob("**/pods/*.yaml")) + \
                       list(sample_dir.glob("**/pods/**/*.yaml"))
            metadata['pod_count'] = len(pod_files)

            # Try to extract cluster version
            cv_files = list(sample_dir.glob("**/clusterversions.yaml")) + \
                      list(sample_dir.glob("**/clusterversions/*.yaml"))

            if cv_files:
                cv_content = cv_files[0].read_text()
                # Simple extraction - look for version field
                for line in cv_content.split('\n'):
                    if 'version:' in line and 'desired' in line.lower():
                        parts = line.split('version:')
                        if len(parts) > 1:
                            version = parts[1].strip().strip('"\'')
                            metadata['cluster_version'] = version
                            break

        except Exception as e:
            logger.warning(f"Failed to extract metadata: {e}")

        return metadata

    def get_sample(self, sample_id: str) -> Optional[Dict]:
        """Get sample from registry by ID."""
        for sample in self.registry['samples']:
            if sample['id'] == sample_id:
                return sample
        return None

    def list_samples(self, tags: Optional[List[str]] = None) -> List[Dict]:
        """List samples, optionally filtered by tags."""
        samples = self.registry['samples']

        if tags:
            samples = [
                s for s in samples
                if any(tag in s.get('tags', []) for tag in tags)
            ]

        return samples

    def validate_sample(self, sample_id: str) -> bool:
        """Validate that a sample is complete and usable."""
        logger.info(f"Validating sample: {sample_id}")

        # Check registry
        sample = self.get_sample(sample_id)
        if not sample:
            logger.error(f"Sample {sample_id} not found in registry")
            return False

        # Check directory exists
        sample_dir = self.samples_dir / sample_id
        if not sample_dir.exists():
            logger.error(f"Sample directory not found: {sample_dir}")
            return False

        # Check for required components
        checks = {
            "Cluster-scoped resources": list(sample_dir.glob("**/cluster-scoped-resources")),
            "Namespaces": list(sample_dir.glob("**/namespaces")),
            "OVN-Kubernetes namespace": list(sample_dir.glob("**/namespaces/ovn-kubernetes")),
        }

        all_passed = True
        for check_name, results in checks.items():
            if results:
                logger.info(f"  ✓ {check_name}: Found")
            else:
                logger.warning(f"  ✗ {check_name}: Missing")
                all_passed = False

        # Check for OVN database dumps
        nbdb_files = list(sample_dir.glob("**/nbdb")) + \
                    list(sample_dir.glob("**/ovn-nbctl-show*"))
        sbdb_files = list(sample_dir.glob("**/sbdb")) + \
                    list(sample_dir.glob("**/ovn-sbctl-show*"))

        if nbdb_files:
            logger.info(f"  ✓ OVN NBDB dump: Found ({len(nbdb_files)} files)")
        else:
            logger.warning("  ✗ OVN NBDB dump: Missing")

        if sbdb_files:
            logger.info(f"  ✓ OVN SBDB dump: Found ({len(sbdb_files)} files)")
        else:
            logger.warning("  ✗ OVN SBDB dump: Missing")

        if all_passed:
            logger.info(f"Sample {sample_id} validation: PASSED")
        else:
            logger.warning(f"Sample {sample_id} validation: PASSED WITH WARNINGS")

        return True

    def export_metadata(self, sample_id: str) -> Optional[Dict]:
        """Export complete metadata for a sample."""
        sample = self.get_sample(sample_id)
        if not sample:
            logger.error(f"Sample {sample_id} not found")
            return None

        sample_dir = self.samples_dir / sample_id

        # Gather detailed metadata
        metadata = dict(sample)
        metadata['sample_path'] = str(sample_dir)
        metadata['size_mb'] = self._get_dir_size_mb(sample_dir)

        # File counts
        metadata['file_counts'] = {
            'total': len(list(sample_dir.rglob('*'))),
            'yaml': len(list(sample_dir.rglob('*.yaml'))),
            'json': len(list(sample_dir.rglob('*.json'))),
            'log': len(list(sample_dir.rglob('*.log'))),
        }

        return metadata

    def _get_dir_size_mb(self, path: Path) -> float:
        """Get directory size in MB."""
        try:
            total = sum(f.stat().st_size for f in path.rglob('*') if f.is_file())
            return round(total / (1024 * 1024), 2)
        except Exception:
            return 0.0

    def remove_sample(self, sample_id: str, delete_files: bool = False) -> bool:
        """Remove sample from registry (optionally delete files)."""
        logger.info(f"Removing sample: {sample_id}")

        sample = self.get_sample(sample_id)
        if not sample:
            logger.error(f"Sample {sample_id} not found in registry")
            return False

        # Remove from registry
        self.registry['samples'] = [
            s for s in self.registry['samples']
            if s['id'] != sample_id
        ]

        # Remove from categories
        for category, sample_ids in self.registry.get('categories', {}).items():
            if sample_id in sample_ids:
                sample_ids.remove(sample_id)

        # Remove from test suites
        for suite_name, suite_data in self.registry.get('test_suites', {}).items():
            if sample_id in suite_data.get('samples', []):
                suite_data['samples'].remove(sample_id)

        self.save_registry()

        # Optionally delete files
        if delete_files:
            sample_dir = self.samples_dir / sample_id
            if sample_dir.exists():
                logger.info(f"Deleting sample directory: {sample_dir}")
                shutil.rmtree(sample_dir)

        logger.info(f"Sample {sample_id} removed")
        return True


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='Manage must-gather sample collection',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        '--samples-dir',
        type=Path,
        default=Path('./samples'),
        help='Directory containing samples'
    )

    parser.add_argument(
        '--registry',
        type=Path,
        default=Path('./sample_registry.json'),
        help='Registry file'
    )

    subparsers = parser.add_subparsers(dest='command', help='Command')

    # Add command
    add_parser = subparsers.add_parser('add', help='Add a new sample')
    add_parser.add_argument('--path', type=Path, required=True, help='Path to must-gather')
    add_parser.add_argument('--id', required=True, help='Sample ID')
    add_parser.add_argument('--name', required=True, help='Sample name')
    add_parser.add_argument('--description', default='', help='Description')
    add_parser.add_argument('--cluster-version', default='unknown', help='Cluster version')
    add_parser.add_argument('--tags', help='Comma-separated tags')
    add_parser.add_argument('--expected-violations', type=int, default=0, help='Expected violations')
    add_parser.add_argument('--notes', default='', help='Notes')

    # List command
    list_parser = subparsers.add_parser('list', help='List samples')
    list_parser.add_argument('--tags', help='Filter by tags (comma-separated)')

    # Validate command
    validate_parser = subparsers.add_parser('validate', help='Validate a sample')
    validate_parser.add_argument('--id', required=True, help='Sample ID')

    # Export command
    export_parser = subparsers.add_parser('export', help='Export sample metadata')
    export_parser.add_argument('--id', required=True, help='Sample ID')
    export_parser.add_argument('--output', type=Path, help='Output file (JSON)')

    # Remove command
    remove_parser = subparsers.add_parser('remove', help='Remove a sample')
    remove_parser.add_argument('--id', required=True, help='Sample ID')
    remove_parser.add_argument('--delete-files', action='store_true', help='Also delete files')

    return parser.parse_args()


def main():
    """Main entrypoint."""
    args = parse_args()

    if not args.command:
        logger.error("No command specified. Use --help for usage.")
        sys.exit(1)

    manager = SampleManager(
        samples_dir=args.samples_dir,
        registry_file=args.registry
    )

    if args.command == 'add':
        tags = args.tags.split(',') if args.tags else []
        success = manager.add_sample(
            sample_path=args.path,
            sample_id=args.id,
            name=args.name,
            description=args.description,
            cluster_version=args.cluster_version,
            tags=tags,
            expected_violations=args.expected_violations,
            notes=args.notes
        )
        sys.exit(0 if success else 1)

    elif args.command == 'list':
        tags = args.tags.split(',') if args.tags else None
        samples = manager.list_samples(tags=tags)

        if not samples:
            logger.info("No samples found")
            sys.exit(0)

        logger.info(f"Found {len(samples)} samples:")
        for sample in samples:
            logger.info(f"  {sample['id']}: {sample['name']}")
            logger.info(f"    Version: {sample.get('cluster_version', 'unknown')}")
            logger.info(f"    Tags: {', '.join(sample.get('tags', []))}")
            logger.info("")

    elif args.command == 'validate':
        success = manager.validate_sample(args.id)
        sys.exit(0 if success else 1)

    elif args.command == 'export':
        metadata = manager.export_metadata(args.id)
        if not metadata:
            sys.exit(1)

        if args.output:
            with open(args.output, 'w') as f:
                json.dump(metadata, f, indent=2)
            logger.info(f"Metadata exported to {args.output}")
        else:
            print(json.dumps(metadata, indent=2))

    elif args.command == 'remove':
        success = manager.remove_sample(args.id, delete_files=args.delete_files)
        sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
