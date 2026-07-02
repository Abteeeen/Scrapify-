"""Generate TypeScript definitions from the FastAPI OpenAPI spec.

The Pydantic models in api.py are the single source of truth for the API
contract; this script projects them into static/types/api.d.ts so the
frontend compiles against the same shapes the backend enforces.

Usage: python scripts/generate_types.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import app  # noqa: E402

OUTPUT = Path(__file__).resolve().parent.parent / "static" / "types" / "api.d.ts"


def ts_type(schema: dict, components: dict) -> str:
    if "$ref" in schema:
        return schema["$ref"].split("/")[-1]
    if "anyOf" in schema:
        return " | ".join(sorted({ts_type(s, components) for s in schema["anyOf"]}))
    if "enum" in schema:
        return " | ".join(f'"{v}"' for v in schema["enum"])
    match schema.get("type"):
        case "string":
            return "string"
        case "integer" | "number":
            return "number"
        case "boolean":
            return "boolean"
        case "null":
            return "null"
        case "array":
            return f"Array<{ts_type(schema.get('items', {}), components)}>"
        case "object":
            value = ts_type(schema["additionalProperties"], components) \
                if isinstance(schema.get("additionalProperties"), dict) else "unknown"
            return f"Record<string, {value}>"
    return "unknown"


def render_interface(name: str, schema: dict, components: dict) -> str:
    lines = [f"export interface {name} {{"]
    required = set(schema.get("required", []))
    for prop, prop_schema in schema.get("properties", {}).items():
        optional = "" if prop in required else "?"
        description = prop_schema.get("description")
        if description:
            lines.append(f"  /** {description} */")
        lines.append(f"  {prop}{optional}: {ts_type(prop_schema, components)};")
    lines.append("}")
    return "\n".join(lines)


def main() -> None:
    spec = app.openapi()
    components = spec.get("components", {}).get("schemas", {})

    blocks = [
        "// GENERATED FILE - do not edit by hand.",
        "// Regenerate with: python scripts/generate_types.py",
        f"// Source of truth: the Pydantic models behind {spec['info']['title']}.",
        "",
    ]
    for name, schema in sorted(components.items()):
        blocks.append(render_interface(name, schema, components))
        blocks.append("")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(blocks))
    print(f"Wrote {len(components)} interfaces to {OUTPUT.relative_to(Path.cwd())}")


if __name__ == "__main__":
    main()
