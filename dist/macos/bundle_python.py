#!/usr/bin/env python3
"""Put the Python that Cemu.app links into the app, so the app opens on Macs without that Python.

    python3 dist/macos/bundle_python.py Cemu.app [--requirements scripts/botw/requirements.txt] [--arch arm64]

Run it with the Python the build linked (CMake's Python3_EXECUTABLE). It copies that Python's library, standard
library and the dylibs its extension modules load into Contents/Resources/python, installs the requirements into
that copy's site-packages, points the app's load command at the copy, compiles the Python files (so nothing writes
__pycache__ into the signed app later) and signs the copied code ad hoc. Scripting.cpp uses Contents/Resources/python
as the Python home when it is there. The app's own executable is signed afterwards, as before. (Not in
Contents/Frameworks: codesign --deep takes the lib/python3.x folder there for a bundle and refuses to sign the app.)
"""
import argparse
import compileall
import os
from pathlib import Path
import shutil
import subprocess
import sys

VERSION = f"python{sys.version_info.major}.{sys.version_info.minor}"
SKIP_FOLDERS = {"test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "__pycache__"}
SKIP_MODULES = ("_tkinter", "_test", "_ctypes_test", "xxlimited", "xxsubtype")
MACHO = {b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"}


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def is_macho(path):
    with open(path, "rb") as stream:
        return stream.read(4) in MACHO


def linked(path):
    """The libraries a Mach-O file loads (every architecture's)."""
    found = []
    for line in run("otool", "-L", str(path)).splitlines():
        if line.startswith("\t"):
            name = line.strip().rsplit(" (compatibility", 1)[0]
            if name not in found:
                found.append(name)
    return found


def ignore(folder, names):
    skipped = {name for name in names if name in SKIP_FOLDERS or name.startswith("config-")}
    if Path(folder).name == "lib-dynload":
        skipped |= {name for name in names if name.startswith(SKIP_MODULES)}
    return skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("app", type=Path)
    parser.add_argument("--requirements", type=Path)
    parser.add_argument("--arch", help="keep only this architecture (and install wheels for it)")
    args = parser.parse_args()
    executables = [path for path in (args.app / "Contents" / "MacOS").iterdir() if path.is_file()]
    if len(executables) != 1:
        raise SystemExit(f"expected one executable in {args.app}/Contents/MacOS")
    executable = executables[0]
    library = next((name for name in linked(executable) if "python" in name.lower()), None)
    if library is None:
        raise SystemExit(f"{executable} does not link Python")
    prefix = Path(sys.base_prefix).resolve()
    real = Path(library).resolve()
    if prefix not in real.parents:
        raise SystemExit(f"{executable} links {library}, which is not this Python ({prefix}): run this script with "
                         "the Python the build linked")

    home = args.app / "Contents" / "Resources" / "python"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    copy = home / Path(library).name
    shutil.copy2(real, copy)
    shutil.copytree(prefix / "lib" / VERSION, home / "lib" / VERSION, ignore=ignore, symlinks=False)
    (home / "lib" / VERSION / "site-packages").mkdir()

    def place(name):
        """Where a library under the prefix goes in the copy."""
        path = Path(name).resolve()
        return copy if path == real else home / path.relative_to(prefix)

    # The extension modules load dylibs of the prefix (libssl, libcrypto, ncurses, ...): copy those too, and load
    # every one from beside the file that needs it.
    pending = [path for path in home.rglob("*") if path.is_file() and not path.is_symlink() and is_macho(path)]
    while pending:
        path = pending.pop()
        for name in linked(path):
            source = Path(name)
            if not source.is_absolute() or prefix not in source.resolve().parents:
                continue
            target = place(name)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source.resolve(), target)
                pending.append(target)
            if target != path:
                run("install_name_tool", "-change", name,
                    "@loader_path/" + os.path.relpath(target, path.parent), str(path))
    run("install_name_tool", "-id", f"@executable_path/../Resources/python/{copy.name}", str(copy))
    run("install_name_tool", "-change", library, f"@executable_path/../Resources/python/{copy.name}",
        str(executable))

    if args.requirements:
        command = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-compile",
                   "--target", str(home / "lib" / VERSION / "site-packages"), "-r", str(args.requirements)]
        if args.arch:
            command += ["--only-binary=:all:", "--platform", f"macosx_13_0_{args.arch}", "--implementation", "cp",
                        "--python-version", f"{sys.version_info.major}.{sys.version_info.minor}"]
        subprocess.run(command, check=True)

    code = [path for path in home.rglob("*") if path.is_file() and not path.is_symlink() and is_macho(path)]
    if args.arch:
        for path in code:
            archs = run("lipo", "-archs", str(path)).split()
            if args.arch in archs and len(archs) > 1:
                run("lipo", str(path), "-thin", args.arch, "-output", str(path))
    for path in code:
        run("codesign", "--force", "--sign", "-", str(path))

    compileall.compile_dir(str(home / "lib" / VERSION), quiet=2, workers=0)
    scripts = args.app / "Contents" / "SharedSupport" / "scripts"
    if scripts.is_dir():
        compileall.compile_dir(str(scripts), quiet=2, workers=0)
    size = sum(path.stat().st_size for path in home.rglob("*") if path.is_file())
    print(f"{home}: Python {sys.version.split()[0]}, {len(code)} libraries, {size / 2 ** 20:.0f} MiB")


if __name__ == "__main__":
    main()
