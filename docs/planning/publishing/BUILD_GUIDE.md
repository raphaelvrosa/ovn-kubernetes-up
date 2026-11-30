# Documentation Build Instructions

## Virtual Environment

A Python virtual environment has been created at: `docs-venv/`

## Activating the Environment

```bash
source docs-venv/bin/activate
```

## Building Documentation

```bash
# Build documentation
mkdocs build

# Serve locally with live reload (http://127.0.0.1:8000)
mkdocs serve

# Build in strict mode (fails on warnings)
mkdocs build --strict
```

## Deactivating

```bash
deactivate
```

## Dependencies

All dependencies are listed in `docs/requirements.txt` and installed in the venv.
