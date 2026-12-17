# Cemu scripting build

This fork adds **Tools → Python scripting…** and **Tools → Memory viewer and
watches…**. Python runs inside Cemu, with a callback at `GX2SwapScanBuffers` on
the emulated CPU thread. The memory window accesses Wii U virtual addresses
through the same checked memory interface.

The USA Wind Waker HD port targets title `0005000010143500`, version 0,
RPX hash `B1C033DD`. See [the port notes](../WindWakerHD/wwhd-port.md) for the scripts and the
feature-by-feature compatibility status. The GameCube address tables are not
valid for this game.

## Build on this Apple Silicon Mac

Install CMake, Ninja, automake, libtool, nasm, and a Python installation with
embedding headers and a shared library. The build helper initializes the
repository's pinned submodules and builds the remaining dependencies with
vcpkg:

```sh
./tools/build-scripting-macos.sh
```

The helper accepts additional CMake arguments, including
`-DPython3_EXECUTABLE=/path/to/python3`. Set `MOLTENVK_PATH` to a local
`libMoltenVK.dylib` if needed. It also looks in Homebrew locations and the
existing Cemu app two directories above this checkout.

Output: `bin/Cemu_release.app`. The helper applies an ad-hoc signature for
local execution. This is a local build: it links the Python installation
selected by CMake and uses that installation's standard library. Keep that
Python installation available; this app is not a standalone Python distribution.

The `arm64-osx-cemu` vcpkg triplet uses Cemu's macOS 13.4 deployment target and
release dependencies. It disables curl 8.14.1's `pipe2` probe because SDK 27
exposes the symbol even though it is unavailable on the deployment target.
The existing application used as a MoltenVK source is not replaced.

## Build on Windows

Not yet built or run on Windows: the steps below follow the CMake setup, untested.

Prerequisites: everything in [BUILD.md's Windows section](../../BUILD.md#windows) (Visual Studio 2022 or 2026 with C++ CMake
tools and a Windows SDK, git), plus a 64-bit **Python 3.10 or newer from python.org**. Tick "Add python.exe to PATH"
in its installer, or pass `-DPython3_EXECUTABLE=C:/path/to/python.exe` to CMake. The Microsoft Store Python and the
"embeddable" zip do not work: they lack the headers and the `python3XY.lib` import library CMake needs.

1. `git clone --recursive` this fork, open the folder in Visual Studio ("Open a local folder").
2. Project → Configure CMake, then build. From a Developer PowerShell instead:

   ```powershell
   cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
   cmake --build build --config Release
   ```

Output: `bin\Cemu_release.exe` (`Cemu_debug.exe` for Debug) with `bin\scripts\` (the bundled scripts) and, copied after every build, the Python
runtime from the install CMake found: `python3XY.dll`, `python3.dll` and its `vcruntime140*.dll`. Cemu imports
`python3XY.dll` at load time, so Windows will not start it without that DLL next to the exe.

Debug builds link the same release Python (python.org does not install debug binaries by default; Scripting.cpp
includes `Python.h` without `_DEBUG`). To build without scripting, pass `-DENABLE_PYTHON_SCRIPTING=OFF`: no Python is
needed and Tools → Python scripting… is greyed out.

### Running the build elsewhere

The Python standard library is found through the install the build used (its path is compiled in as
`CEMU_PYTHON_HOME`; Tools → Python scripting… → Output prints the one in use). To run Cemu on a PC without that
install, copy the whole Python folder (the one holding `python.exe`, `Lib` and `DLLs`) to a folder named `python`
next to `Cemu_release.exe`. When `python\Lib\os.py` exists there, Cemu uses it instead. It must be the same Python
version as the DLL next to the exe. Packages your scripts import (none of the bundled ones need any) go in
`python\Lib\site-packages`.

### Script data

Scripts write their files (recordings, `perf.json`, settings) to `%TEMP%\cemu-wwhd-scripting-<user name>\`, or to
the folder in the `CEMU_WW_DATA_DIR` environment variable.

### BotW menu game data

Nothing made from the game ships with this fork. The first time `botw_menu.py` runs with Breath of the Wild, it
reads the game's own files through Cemu (`cemu.files`: base, update and DLC as the game sees them) on a background
thread while you play, and writes the menu's data (flags, actors, maps, event flows, icons, fonts) to:

- Windows: `%LOCALAPPDATA%\Cemu\scripting\botw\gamedata\`
- macOS: `~/Library/Application Support/Cemu/scripting/botw/gamedata/`
- Linux: `$XDG_DATA_HOME/Cemu/scripting/botw/gamedata/` (`~/.local/share/...`)

or to the folder in `CEMU_BOTW_DATA`. It runs by itself and shows nothing over the game (the script output says
when it starts and ends); the next start of `botw_menu.py` uses it. The collision files for the ground panel
(about 1 GB) come last, after the rest is usable. It is built again only when the game's version changes; a build
cut short (Cemu closed) continues where it was next time. The event
flowcharts need the `evfl` Python library (`python -m pip install evfl` for the Python Cemu uses); without it the
Event flows page is empty and the rest works. `demo_names.json` (your own names for the DemoNNN_N flows) is read
from the data folder or from the `botw` folder above it.

For development, `scripts/botw/decode.py` still builds the same data from a dump folder.

## Run scripts

Open **Tools → Python scripting…**. As in the Dolphin fork's Scripts panel, it
shows your script folder as a tree with a checkbox per script:

- **Tick** a script (or double-click it) to run it; untick to stop it. A ticked
  script starts on the next game frame (or when a game launches) and starts again
  with every later game until you untick it. Ticking a folder ticks every script in it.
- **Choose folder…** points the panel at any folder of scripts; it is remembered.
  Packages beside the scripts (such as `ww/`) become importable. Without a choice
  the panel uses Cemu's data-folder `scripts`, else the scripts bundled in the app.
- **★ Favorite** (or right-click → Add favorite) pins scripts to a Favorites group
  at the top. Right-click also offers Restart, Show in folder and Copy path.
- Scripts named `_*.py` are ticked automatically when Cemu starts (Dolphin autorun).
- The **State** column shows running/waiting/finished, or the error's last line;
  full tracebacks and `print` output are in **Output**.
- **Stop all** unticks everything and stops scripts immediately, even when paused.
- **Show script windows** reopens script windows you closed (closing one hides it;
  the script keeps running).

Python packages (folders with `__init__.py`), `tests` folders and `__pycache__`
are not listed, since they hold library or host-side code rather than scripts.

The repeatable command-line option queues scripts for the first game frame:

```sh
bin/Cemu_release.app/Contents/MacOS/Cemu_release \
  --game /path/to/TWWHDUSA/code/cking.rpx \
  --script scripts/tww_inspector.py
```

Python uses normal host file and module access. The `cemu` API exposes checked
big-endian memory operations, frame callbacks and coroutines, title metadata,
and GamePad input observation/overrides. The API and execution limits are
documented in [the runtime notes](../../src/scripting/README.md).

For watches, JSON import, pointer chains, typed editing, and bounded memory
search, see [Memory Engine](memory-engine.md).

## Verification

The focused runtime harness compiles the actual C++ runtime against a synthetic
MMU and embeds Python. It exercises invalid memory ranges, coroutine timing,
script cleanup, cancellation, exceptions, and controller overrides:

```sh
python3 src/scripting/tests/run_host_tests.py
python3 scripts/tests/test_wwhd_ports.py
```

The second command runs the WWHD scripts against synthetic guest memory.

The port tests use synthetic guest memory and cannot establish in-game behavior.
Live game validation and build results are recorded separately in the port
notes rather than inferred from host tests.
