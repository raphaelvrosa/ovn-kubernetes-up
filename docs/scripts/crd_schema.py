#!/usr/bin/env python3
# ABOUT: Checks a Kubernetes object against the structural OpenAPI schema of its CRD.
# ABOUT: Used by validate-api-examples.py; covers what the API server rejects before CEL rules run.

import re
from typing import Any, Dict, List, Optional

# Fields every object carries; a CRD schema may only constrain metadata.name.
TOP_LEVEL_SKIP = {'apiVersion', 'kind', 'metadata'}


def schema_for(crd: Dict, api_version: str) -> Optional[Dict]:
    """Return the openAPIV3Schema of the CRD version named by an object's apiVersion."""
    version = api_version.rsplit('/', 1)[-1]
    for entry in crd.get('spec', {}).get('versions', []):
        if entry.get('name') == version:
            return entry.get('schema', {}).get('openAPIV3Schema')
    return None


def served_versions(crd: Dict) -> List[str]:
    return [v.get('name') for v in crd.get('spec', {}).get('versions', []) if v.get('served', True)]


def validate_object(obj: Dict, schema: Dict) -> List[str]:
    """Return one message per structural violation; an empty list means the object fits."""
    errors: List[str] = []
    # Reason: some kinds are singletons whose schema pins the object name
    # (EgressFirewall and EgressQoS must be called "default").
    name_schema = schema.get('properties', {}).get('metadata', {}).get('properties', {}).get('name')
    name = (obj.get('metadata') or {}).get('name')
    if name_schema and isinstance(name, str):
        _validate(name, name_schema, 'metadata.name', errors)
    for key, sub in schema.get('properties', {}).items():
        if key in TOP_LEVEL_SKIP or key not in obj:
            continue
        # Reason: a page may show only an object's metadata and elide the rest
        # as "spec:" followed by a comment, which parses as null.
        if obj[key] is None:
            continue
        _validate(obj[key], sub, key, errors)
    for key in obj:
        if key not in TOP_LEVEL_SKIP and key not in schema.get('properties', {}):
            errors.append(f"{key}: unknown field")
    for key in schema.get('required', []):
        if key not in obj:
            errors.append(f"{key}: required field is missing")
    return errors


def _type_ok(value: Any, expected: str) -> bool:
    if expected == 'object':
        return isinstance(value, dict)
    if expected == 'array':
        return isinstance(value, list)
    if expected == 'string':
        return isinstance(value, str)
    if expected == 'boolean':
        return isinstance(value, bool)
    if expected == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _validate(value: Any, schema: Dict, path: str, errors: List[str]) -> None:
    if schema.get('x-kubernetes-int-or-string'):
        if not isinstance(value, (int, str)) or isinstance(value, bool):
            errors.append(f"{path}: must be an integer or a string")
        return
    if schema.get('x-kubernetes-preserve-unknown-fields') and 'properties' not in schema:
        return

    expected = schema.get('type')
    if value is None:
        if not schema.get('nullable'):
            errors.append(f"{path}: must not be null")
        return
    if expected and not _type_ok(value, expected):
        errors.append(f"{path}: must be of type {expected}, found {type(value).__name__}")
        return

    if 'enum' in schema and value not in schema['enum']:
        allowed = ', '.join(str(v) for v in schema['enum'])
        errors.append(f"{path}: value {value!r} is not one of: {allowed}")

    if isinstance(value, str):
        if 'maxLength' in schema and len(value) > schema['maxLength']:
            errors.append(f"{path}: longer than {schema['maxLength']} characters")
        if 'minLength' in schema and len(value) < schema['minLength']:
            errors.append(f"{path}: shorter than {schema['minLength']} characters")
        if 'pattern' in schema and not re.search(schema['pattern'], value):
            errors.append(f"{path}: does not match pattern {schema['pattern']}")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if 'maximum' in schema and value > schema['maximum']:
            errors.append(f"{path}: greater than {schema['maximum']}")
        if 'minimum' in schema and value < schema['minimum']:
            errors.append(f"{path}: less than {schema['minimum']}")
    elif isinstance(value, list):
        if 'maxItems' in schema and len(value) > schema['maxItems']:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if 'minItems' in schema and len(value) < schema['minItems']:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        items = schema.get('items')
        if isinstance(items, dict):
            for i, item in enumerate(value):
                _validate(item, items, f"{path}[{i}]", errors)
        keys = schema.get('x-kubernetes-list-map-keys')
        if schema.get('x-kubernetes-list-type') == 'map' and keys:
            seen = set()
            for item in value:
                if not isinstance(item, dict):
                    continue
                ident = tuple(str(item.get(k)) for k in keys)
                if ident in seen:
                    errors.append(f"{path}: duplicate entry for {', '.join(keys)} = {', '.join(ident)}")
                seen.add(ident)
    elif isinstance(value, dict):
        _validate_object_fields(value, schema, path, errors)


def _validate_object_fields(value: Dict, schema: Dict, path: str, errors: List[str]) -> None:
    properties = schema.get('properties')
    additional = schema.get('additionalProperties')
    for key in schema.get('required', []):
        if key not in value:
            errors.append(f"{path}.{key}: required field is missing")
    if 'maxProperties' in schema and len(value) > schema['maxProperties']:
        errors.append(f"{path}: more than {schema['maxProperties']} fields")
    if 'minProperties' in schema and len(value) < schema['minProperties']:
        errors.append(f"{path}: fewer than {schema['minProperties']} fields")
    for key, item in value.items():
        if properties and key in properties:
            _validate(item, properties[key], f"{path}.{key}", errors)
        elif isinstance(additional, dict):
            _validate(item, additional, f"{path}.{key}", errors)
        elif properties is not None and not schema.get('x-kubernetes-preserve-unknown-fields'):
            # Reason: the API server prunes or rejects fields a structural schema
            # does not declare, so an example that uses one is misleading.
            errors.append(f"{path}.{key}: unknown field")
