# OVN-Kubernetes Documentation

This directory contains the source for the comprehensive ovn-kubernetes documentation.

## 📁 Directory Structure

```
docs/
├── index.md                           # Documentation home page
├── mkdocs.yml                         # MkDocs configuration (in repo root)
├── requirements.txt                   # Python dependencies
│
├── planning/                          # Documentation-initiative working papers
│   │                                  #   (not part of the published site)
│   ├── roadmap/                      # Roadmap, schedule, requirements, risks
│   ├── standards/                    # Style guide, diagram and review standards
│   ├── publishing/                   # Site build, versioning, GitHub Pages
│   ├── automation/                   # Linter and pre-commit configuration
│   ├── progress/                     # Week and phase progress summaries
│   ├── validation/                   # Validation, audit and health reports
│   ├── retrospectives/               # Per-phase retrospectives
│   └── revision/                     # Revision-project plans and reports
│
├── architecture/                      # Architecture documentation
│   ├── c4/                           # C4 architecture diagrams (Phase 1)
│   ├── decisions/                    # Architecture Decision Records
│   └── components/                   # Component architecture
│
├── controllers/                       # Controller documentation (Phase 2)
│   ├── cluster-manager/              # Cluster manager controllers
│   ├── ovn-controller/               # OVN controller controllers
│   └── node/                         # Node controllers
│
├── api-reference/                     # API reference documentation
│   ├── crds/                         # CRD documentation (Phase 5)
│   ├── examples/                     # Example manifests
│   └── migrations/                   # Version migration guides
│
├── traffic-flows/                     # Traffic flow documentation (Phase 4)
│   ├── pod-lifecycle/                # Pod lifecycle flows
│   ├── service-loadbalancing/        # Service load balancing flows
│   ├── egress-traffic/               # Egress traffic flows
│   └── advanced-flows/               # Advanced network flows
│
├── testing/                           # Testing documentation (Phase 3)
│   ├── unit-testing/                 # Unit testing guides
│   ├── integration-testing/          # Integration testing guides
│   └── e2e-testing/                  # E2E testing guides
│
├── ontology/                          # Ontology generation (Phase 6)
│   ├── schema/                       # Ontology schemas (OWL/Turtle)
│   ├── extractors/                   # Code extraction tools
│   ├── builder/                      # Ontology building tools
│   └── tools/                        # Runtime validation tools
│
├── templates/                         # Documentation templates
│   ├── controller-template.md        # Controller documentation template
│   ├── crd-template.md              # CRD documentation template
│   └── flow-template.md             # Traffic flow template
│
└── scripts/                           # Automation scripts (Phase 8)
    ├── linters/                      # Documentation linters
    ├── hooks/                        # Pre-commit hooks
    └── sync/                         # Code-doc sync tools
```

## 🚀 Getting Started

### Prerequisites

- Python 3.11+
- pip (Python package manager)
- Git

### Local Setup

1. **Install dependencies**:
   ```bash
   cd /path/to/ovn-kubernetes
   pip install -r docs/requirements.txt
   ```

2. **Build documentation**:
   ```bash
   mkdocs build
   ```

3. **Serve locally** (with live reload):
   ```bash
   mkdocs serve
   ```
   
   Open http://127.0.0.1:8000 in your browser.

### Docker Setup (Alternative)

```bash
# Build and serve using Docker
docker run --rm -it -p 8000:8000 -v ${PWD}:/docs squidfunk/mkdocs-material
```

## 📝 Documentation Initiative

This documentation is part of a comprehensive 32-week initiative to create living, maintainable documentation for ovn-kubernetes. 

### Key Documents

All working papers for the initiative live under [`planning/`](planning/README.md)
and are deliberately excluded from the published MkDocs site.

- **[DOCUMENTATION_ROADMAP.md](planning/roadmap/DOCUMENTATION_ROADMAP.md)** - Complete roadmap and approach
- **[DOCUMENTATION_SCHEDULE.md](planning/roadmap/DOCUMENTATION_SCHEDULE.md)** - Detailed schedule with task tracking
- **[RISK_ANALYSIS.md](planning/roadmap/RISK_ANALYSIS.md)** - Risk analysis and shortcomings

### Current Status

- **Phase**: Preparation (Phase 0)
- **Status**: Environment setup complete, awaiting approval to start
- **Next**: Phase 1 - Foundation & Architecture (4 weeks)

### Progress Tracking

See [DOCUMENTATION_SCHEDULE.md](planning/roadmap/DOCUMENTATION_SCHEDULE.md) for detailed progress tracking.

## 🏗️ Project Phases

1. **Phase 1 (Weeks 1-4)**: Foundation & Architecture
2. **Phase 2 (Weeks 5-12)**: Controller Deep Dives
3. **Phase 3 (Weeks 13-16)**: Testing & Coverage
4. **Phase 4 (Weeks 17-20)**: Traffic Flows & Sequence Diagrams
5. **Phase 5 (Weeks 21-24)**: Enhanced API Reference
6. **Phase 6 (Weeks 25-32)**: Ontology Generation Pipeline
7. **Phase 7 (Weeks 25-28)**: Documentation Publishing (parallel)
8. **Phase 8 (Weeks 29-32)**: Continuous Maintenance (parallel)

## 🤝 Contributing to Documentation

### Using Templates

Templates are provided in `docs/templates/` for consistent documentation:

- **Controller Documentation**: Use `controller-template.md`
- **CRD Documentation**: Use `crd-template.md` (to be created in Phase 5)
- **Traffic Flow Documentation**: Use `flow-template.md` (to be created in Phase 4)

### Documentation Standards

See the documentation style guide (to be created in Phase 1, Week 4).

Key principles:
- **Accuracy**: Documentation must reflect current code
- **Completeness**: Cover all aspects of the feature
- **Clarity**: Write for software engineers with Go/Kubernetes knowledge
- **Maintainability**: Use automation where possible

### Workflow

1. Create a branch: `git checkout -b docs/feature-name`
2. Write documentation using appropriate template
3. Preview locally: `mkdocs serve`
4. Commit and push
5. Create pull request
6. Address review comments

## 🔧 Automation & Tools

### Documentation Linting (Phase 8)

```bash
# Check for broken links
python scripts/linters/link_checker.py

# Validate API examples
python scripts/linters/api_validator.py

# Run all linters
python scripts/linters/doc_linter.py
```

### Pre-commit Hooks (Phase 8)

```bash
# Install pre-commit hooks
pre-commit install

# Run manually
pre-commit run --all-files
```

### Ontology Tools (Phase 6)

```bash
# Extract ontology from code
python ontology/extractors/controller_extractor.py

# Build complete ontology
python ontology/builder/ontology_builder.py

# Validate cluster configuration
python ontology/tools/runtime_validator.py
```

## 📊 Documentation Metrics

Track documentation health:

- **Coverage**: % of controllers documented
- **Freshness**: Time since last update
- **Quality**: Broken links, validation errors
- **Usage**: Page views, engagement

(Tracking to be implemented in Phase 8)

## 🐛 Reporting Issues

Found an issue in the documentation?

1. **Check existing issues**: [GitHub Issues](https://github.com/ovn-org/ovn-kubernetes/issues)
2. **Create new issue**: Use "Documentation" label
3. **Provide details**: Page URL, issue description, suggested fix

## 📚 Additional Resources

- **[MkDocs Material Documentation](https://squidfunk.github.io/mkdocs-material/)**
- **[Mermaid Diagram Syntax](https://mermaid-js.github.io/mermaid/)**
- **[Markdown Guide](https://www.markdownguide.org/)**

## 📄 License

Documentation is licensed under the same license as the ovn-kubernetes project.

See [LICENSE](../LICENSE) in the repository root.

---

**Questions?** Open an issue or ask in the [ovn-org Slack](https://ovn-org.slack.com).

**Last Updated**: 2026-04-14  
**Documentation Version**: 1.0 (In Development)
