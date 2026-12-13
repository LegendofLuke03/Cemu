#!/bin/bash
set -euo pipefail

cemu_root="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "$(uname -m)" != arm64 ]]; then
    echo "This build helper targets Apple Silicon. See BUILD.md for other hosts." >&2
    exit 1
fi

cemu_moltenvk="${MOLTENVK_PATH:-}"
if [[ -z "$cemu_moltenvk" ]]; then
    for candidate in /opt/homebrew/lib/libMoltenVK.dylib /usr/local/lib/libMoltenVK.dylib \
        /opt/homebrew/opt/molten-vk/lib/libMoltenVK.dylib \
        "$cemu_root/dependencies/MoltenVK/lib/libMoltenVK.dylib" \
        "$cemu_root/../../Cemu_release.app/Contents/Frameworks/libMoltenVK.dylib" \
        /Applications/Cemu.app/Contents/Frameworks/libMoltenVK.dylib; do
        if [[ -f "$candidate" ]]; then
            cemu_moltenvk="$candidate"
            break
        fi
    done
fi
if [[ ! -f "$cemu_moltenvk" ]]; then
    cat >&2 <<'EOF2'
No libMoltenVK.dylib found. Cemu needs the "privateapi" MoltenVK build (see BUILD.md). Either:
  (cd ~/Downloads && curl -L -O https://github.com/KhronosGroup/MoltenVK/releases/download/v1.4.1/MoltenVK-macos-privateapi.tar && tar xf MoltenVK-macos-privateapi.tar)
  MOLTENVK_PATH="$(find ~/Downloads/MoltenVK -name libMoltenVK.dylib | head -1)" ./tools/build-scripting-macos.sh
or point MOLTENVK_PATH at an existing copy (for example inside another Cemu.app's Contents/Frameworks).
EOF2
    exit 1
fi

git -C "$cemu_root" submodule update --init --recursive --jobs 6
VCPKG_MAX_CONCURRENCY="${VCPKG_MAX_CONCURRENCY:-8}" cmake -S "$cemu_root" -B "$cemu_root/build" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DMACOS_BUNDLE=ON -DENABLE_PYTHON_SCRIPTING=ON \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=13.4 -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
    -DCMAKE_MAKE_PROGRAM="$(command -v ninja)" \
    -DVCPKG_OVERLAY_TRIPLETS="$cemu_root/cmake/vcpkg-triplets" \
    -DVCPKG_TARGET_TRIPLET=arm64-osx-cemu -DMOLTENVK_PATH="$cemu_moltenvk" "$@"
cmake --build "$cemu_root/build" --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-8}"
codesign --force --deep --sign - "$cemu_root/bin/Cemu_release.app"
echo "Built $cemu_root/bin/Cemu_release.app"
