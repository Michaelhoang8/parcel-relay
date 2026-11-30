"""Build a pinned DCMTK release with a loopback-only listener patch.

No global installs. Set CC/CXX or supply --cc/--cxx for a local toolchain.
Windows CI can use an initialized MSVC environment. Local MinGW UCRT is also
supported; the obsolete _set_output_format feature probe is disabled there.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "108acdae424d6999b2e398243938d8c563315ecf"
ARCHIVE_SHA = "f0d03f7e92f7e66136e9911e63881c9f3c6fc3bd11471c4c8b262a76801a3d76"
ORIGINAL_SHA = "9c854a99738b042d48d5ebfff8c8e50fcbf00c7e3f030ec9494b60c220a95694"
PATCHED_SHA = "f3a4e731b98736df9f27e2d177828871827c37b6d33bf79992c5a2ddebb44c38"
URL = f"https://api.github.com/repos/DCMTK/dcmtk/tarball/{COMMIT}"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cmake", default="cmake")
    parser.add_argument("--ninja", default=shutil.which("ninja"))
    parser.add_argument("--cc")
    parser.add_argument("--cxx")
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=1)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    source = runtime / "source" / "DCMTK-dcmtk-108acda"
    archive = runtime / "research" / "dcmtk-source.tar.gz"
    archive.parent.mkdir(exist_ok=True)
    if not archive.exists():
        request = urllib.request.Request(
            URL, headers={"User-Agent": "Parcel-Relay-source-build"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read(80_000_001)
        if len(raw) > 80_000_000 or digest(raw) != ARCHIVE_SHA:
            raise SystemExit("Official source archive does not match the pinned SHA256")
        archive.write_bytes(raw)
    if digest(archive.read_bytes()) != ARCHIVE_SHA:
        raise SystemExit("Cached source archive mismatch")
    if not source.exists():
        source.parent.mkdir(exist_ok=True)
        with tarfile.open(archive) as tar:
            tar.extractall(source.parent, filter="data")
    file = source / "dcmnet" / "libsrc" / "dul.cc"
    raw = file.read_bytes()
    if digest(raw) == ORIGINAL_SHA:
        pairs = [
            (
                b"server6.sin6_addr = in6addr_any;",
                b"server6.sin6_addr = in6addr_loopback;",
            ),
            (
                b"server.sin_addr.s_addr = INADDR_ANY;",
                b"server.sin_addr.s_addr = htonl(INADDR_LOOPBACK);",
            ),
        ]
        for before, after in pairs:
            if raw.count(before) != 1:
                raise SystemExit("Loopback patch context differs")
            raw = raw.replace(before, after)
        file.write_bytes(raw)
    if digest(file.read_bytes()) != PATCHED_SHA:
        raise SystemExit("Patched listener source differs")
    build = runtime / "native-build"
    flags = [
        "-DCMAKE_BUILD_TYPE=Release",
        "-DBUILD_SHARED_LIBS=OFF",
        "-DDCMTK_ENABLE_PRIVATE_TAGS=OFF",
        "-DDCMTK_ENABLE_CHARSET_CONVERSION=OFF",
        "-DDCMTK_DEFAULT_DICT=builtin",
    ]
    flags += [
        f"-DDCMTK_WITH_{feature}=OFF"
        for feature in (
            "OPENSSL",
            "PNG",
            "TIFF",
            "XML",
            "ZLIB",
            "ICONV",
            "ICU",
            "WRAP",
            "SNDFILE",
            "OPENJPEG",
        )
    ]
    if args.cc:
        flags.append(f"-DCMAKE_C_COMPILER={args.cc}")
    if args.cxx:
        flags.append(f"-DCMAKE_CXX_COMPILER={args.cxx}")
    if os.name == "nt":
        flags.append("-DHAVE__SET_OUTPUT_FORMAT:BOOL=OFF")
        if args.cc and "clang" in args.cc.lower():
            flags.append("-DCMAKE_EXE_LINKER_FLAGS=-static")
    if args.ninja:
        flags += ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={args.ninja}"]
    if not args.verify_only:
        subprocess.run(
            [args.cmake, "-S", str(source), "-B", str(build), *flags],
            check=True,
            timeout=180,
        )
        subprocess.run(
            [
                args.cmake,
                "--build",
                str(build),
                "--config",
                "Release",
                "--target",
                "storescp",
                "storescu",
                "dcmdump",
                "--parallel",
                str(args.jobs),
            ],
            check=True,
            timeout=900,
        )
    suffix = ".exe" if os.name == "nt" else ""
    binaries = {}
    for name in ("storescp", "storescu", "dcmdump"):
        binary = build / "bin" / (name + suffix)
        if (
            not binary.exists()
            and (build / "bin" / "Release" / (name + suffix)).exists()
        ):
            shutil.copy2(build / "bin" / "Release" / (name + suffix), binary)
        raw = binary.read_bytes()
        version = subprocess.check_output([str(binary), "--version"], timeout=5).decode(
            errors="replace"
        )
        if "3.7.1" not in version:
            raise SystemExit("Unexpected native version")
        binaries[name] = {"sha256": digest(raw), "bytes": len(raw), "version": version}
    result = {
        "schema": 1,
        "commit": COMMIT,
        "archive_sha256": ARCHIVE_SHA,
        "upstream_listener_sha256": ORIGINAL_SHA,
        "loopback_listener_sha256": PATCHED_SHA,
        "binaries": binaries,
        "limits": "Local DCMTK source build; only the two default listener addresses are patched. No TLS, compression, private dictionary or production deployment claim.",
    }
    (runtime / "native-manifest.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps({"verified": list(binaries), "version": "3.7.1"}))


if __name__ == "__main__":
    main()
