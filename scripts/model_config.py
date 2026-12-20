"""Resolve an agent role to a provider-specific model and fallback ladder (HIR-1250).

Reads `config/models.json` so skills, orchestrators, and external harnesses never hardcode
vendor model IDs. Pure lookup logic (`resolve_role`) plus a thin CLI wrapper.

Does NOT: call any model API, mutate config, or check provider quotas.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "models.json"


def load_config(path: Path | None = None) -> dict:
    """Load the model-tier configuration from JSON."""
    return json.loads((path or DEFAULT_CONFIG).read_text(encoding="utf-8"))


def resolve_role(
    role: str,
    provider: str | None = None,
    config: dict | None = None,
) -> dict:
    """Return the abstract tier, primary model, and fallback ladder for `role`.

    Raises ValueError for an unknown role, unknown provider, or a model reserved for
    humans (`reserved_for_human`).
    """
    cfg = config if config is not None else load_config()
    roles = cfg.get("roles") or {}
    if role not in roles:
        raise ValueError(f"unknown role {role!r}; known roles: {', '.join(sorted(roles))}")
    tier = roles[role]
    prov = provider or cfg.get("default_provider")
    providers = cfg.get("providers") or {}
    if prov not in providers:
        raise ValueError(
            f"unknown provider {prov!r}; known providers: {', '.join(sorted(providers))}"
        )
    ladder = providers[prov].get(tier) or []
    if not ladder:
        raise ValueError(f"provider {prov!r} defines no models for tier {tier!r}")
    reserved = {m.lower() for m in cfg.get("reserved_for_human") or []}
    for entry in ladder:
        if entry["model"].lower() in reserved:
            raise ValueError(f"model {entry['model']!r} is reserved for human use only")
    return {
        "role": role,
        "tier": tier,
        "provider": prov,
        "primary": ladder[0],
        "ladder": ladder,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--role", required=True, help="Agent role name (e.g. worker, reviewer)")
    parser.add_argument("--provider", default=None, help="Provider key (default from config)")
    parser.add_argument("--config", type=Path, default=None, help="Path to models.json")
    args = parser.parse_args(argv)
    try:
        out = resolve_role(args.role, provider=args.provider, config=load_config(args.config))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
