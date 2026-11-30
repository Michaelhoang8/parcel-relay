# Native toolchain provenance

DCMTK **3.7.1**, released 15 October 2026, is built from official commit `108acdae424d6999b2e398243938d8c563315ecf`.

- [Official release](https://github.com/DCMTK/dcmtk/releases/tag/DCMTK-3.7.1)
- [Pinned source archive](https://api.github.com/repos/DCMTK/dcmtk/tarball/108acdae424d6999b2e398243938d8c563315ecf)
- Archive SHA256: `f0d03f7e92f7e66136e9911e63881c9f3c6fc3bd11471c4c8b262a76801a3d76`
- [Exact upstream copyright and third-party notices](../sources/notices/DCMTK-COPYRIGHT.txt)
- [Recorded local build and binary hashes](../evidence/feasibility/toolchain.json)

`scripts/bootstrap.py` checks the archive hash and exact upstream listener file, then applies two address substitutions in `dcmnet/libsrc/dul.cc`: IPv4 `INADDR_ANY` becomes `htonl(INADDR_LOOPBACK)` and IPv6 `in6addr_any` becomes `in6addr_loopback`. The script verifies the complete patched-file hash. There are no DIMSE, PDU, pixel, storage or acknowledgement changes. The resulting binaries are a project-specific local build, not unmodified official release binaries.

The application uses `storescu`, `storescp` and `dcmdump`. Its built-in standard dictionary is enabled; private tags, charset conversion and optional TLS/compression/image dependencies are disabled. The selected source is uncompressed Explicit VR Little Endian. This build is deliberately narrower than a general DCMTK deployment.

The local Windows execution reused an existing owned CMake 4.5.1, LLVM-MinGW 20261117 UCRT toolchain and Ninja. Only one compilation job ran. The Windows UCRT build sets `HAVE__SET_OUTPUT_FORMAT=OFF`: the obsolete MSVCRT function was incorrectly detected by a configure probe. The LLVM build links its runtime statically.

An earlier official Windows binary ZIP was downloaded and hash-checked but could not start because it referenced debug runtime DLLs `VCRUNTIME140D.dll` and `ucrtbased.dll`. The project did not install those DLLs or substitute files from an unofficial source; it built the pinned official source instead. That failed binary is not used by the app.

Example explicit local compiler invocation:

```powershell
python scripts/bootstrap.py --cmake C:/tools/cmake/bin/cmake.exe --ninja C:/tools/ninja.exe --cc C:/tools/llvm/bin/clang.exe --cxx C:/tools/llvm/bin/clang++.exe
```

Those paths are examples; supply installed or independently verified owned tools. The bootstrap does not install a compiler globally. CI records its own native binary identities, which naturally differ from the local Windows build.

`python scripts/bootstrap.py --verify-only` checks the retained source/patch and built binary versions without compiling again. Runtime binaries and caches stay ignored. Published evidence binds the exact binary hashes used for each run.
