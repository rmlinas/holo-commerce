from __future__ import annotations

import argparse
import importlib.metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pins(path: Path) -> dict[str, str]:
    result = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("-r"):
            continue
        name, separator, version = line.partition("==")
        if not separator:
            raise SystemExit(f"Requirement is not exactly pinned: {path}: {line}")
        result[name.lower().replace("_", "-")] = version
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--installed", action="store_true")
    arguments = parser.parse_args()
    production_input = pins(ROOT / "requirements.in")
    development_input = pins(ROOT / "requirements-dev.in")
    production = pins(ROOT / "requirements.lock")
    development = pins(ROOT / "requirements-dev.lock")
    for name, version in production_input.items():
        assert production.get(name) == version, f"Production lock mismatch for {name}"
    for name, version in development_input.items():
        assert development.get(name) == version, f"Development lock mismatch for {name}"
    for name, version in production.items():
        assert development.get(name) == version, f"Development lock differs for {name}"
    if arguments.installed:
        for name, version in development.items():
            installed = importlib.metadata.version(name)
            assert installed == version, f"Installed {name}=={installed}, expected {version}"
    print(
        f"Lockfile contracts OK: {len(production)} production, {len(development)} development packages"
    )


if __name__ == "__main__":
    main()
