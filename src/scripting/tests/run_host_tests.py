#!/usr/bin/env python3
"""Build/run the native runtime against a synthetic MMU without Cemu dependencies."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-config", default=sys.executable + "-config")
    parser.add_argument("--cxx", default=os.environ.get("CXX", "clang++"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    scripting = root / "scripting"
    flags = shlex.split(subprocess.check_output(
        [args.python_config, "--embed", "--cflags", "--ldflags"], text=True))
    # The assertions are the test oracle, even if python-config supplies -DNDEBUG.
    flags = [flag for flag in flags if flag != "-DNDEBUG"]
    with tempfile.TemporaryDirectory(prefix="cemu-python-host-") as temporary:
        build = Path(temporary)
        (build / "scripting").mkdir()
        source = (scripting / "bootstrap.py").read_bytes()         # as CMake writes it (Bootstrap.h.in)
        data = "\n".join("".join(f"0x{b:02x}," for b in source[i:i + 32]) for i in range(0, len(source), 32))
        (build / "scripting" / "Bootstrap.h").write_text(
            (scripting / "Bootstrap.h.in").read_text().replace("@CEMU_SCRIPTING_BOOTSTRAP_BYTES@", data))
        (build / "scripting" / "PythonConfig.h").write_text(
            '#pragma once\n#define CEMU_PYTHON_HOME R"CEMU_PATH(' + sys.base_prefix + ')CEMU_PATH"\n' +
            '#define CEMU_PYTHON_EXECUTABLE R"CEMU_PATH(' + sys.executable + ')CEMU_PATH"\n')
        executable = build / "runtime_host_test"
        command = [args.cxx, "-std=c++20", "-DCEMU_HAS_PYTHON=1", "-pthread",
                   "-I" + str(scripting / "tests" / "host_stubs"),
                   "-I" + str(build), "-I" + str(root),
                   str(scripting / "Scripting.cpp"), str(scripting / "GuestMemory.cpp"),
                   str(scripting / "ScriptGui.cpp"), str(scripting / "MeshProjector.cpp"), str(scripting / "ScriptFast.cpp"), str(scripting / "ScriptFastGuest.cpp"),
                   str(scripting / "tests" / "runtime_host_test.cpp"),
                   "-o", str(executable), *flags]
        subprocess.run(command, check=True)
        # The bundled WWHD scripts also run inside the real runtime (empty game globals).
        environment = dict(os.environ, CEMU_TEST_SCRIPTS=str(root.parent / "scripts"))
        subprocess.run([str(executable)], check=True, timeout=60, env=environment)


if __name__ == "__main__":
    main()
