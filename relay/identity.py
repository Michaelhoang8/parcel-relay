from pathlib import Path
from importlib.metadata import version
import platform

from .contract import Rejected, canonical, sha
from .native import binary_identity

ROOT = Path(__file__).resolve().parents[1]


def inventory():
    files = {
        path.relative_to(ROOT).as_posix(): sha(path.read_bytes())
        for path in sorted((ROOT / "relay").glob("*.py"))
    }
    files["requirements.txt"] = sha((ROOT / "requirements.txt").read_bytes())
    return files


LOADED = inventory()


def method():
    current = inventory()
    if current != LOADED:
        raise Rejected(
            "Loaded implementation differs from disk; restart before admitting work"
        )
    result = {
        "sources": current,
        "native": binary_identity(),
        "runtime": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("pydicom", "numpy", "Pillow")},
        },
        "protocol": "DCMTK 3.7.1, loopback-only bind patch; Explicit VR Little Endian MR subset",
    }
    return {**result, "id": sha(canonical(result))}
