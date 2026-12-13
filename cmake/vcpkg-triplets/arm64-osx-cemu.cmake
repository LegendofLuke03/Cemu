# Match Cemu's minimum macOS version instead of the build machine's OS version.
set(VCPKG_TARGET_ARCHITECTURE arm64)
set(VCPKG_CRT_LINKAGE dynamic)
set(VCPKG_LIBRARY_LINKAGE static)
set(VCPKG_CMAKE_SYSTEM_NAME Darwin)
set(VCPKG_OSX_ARCHITECTURES arm64)
set(VCPKG_OSX_DEPLOYMENT_TARGET 13.4)
set(VCPKG_BUILD_TYPE release)

if(PORT STREQUAL "curl")
    # curl 8.14.1's link-only feature probe sees pipe2 in SDK 27, but the
    # function is unavailable on our deployment target. Use its pipe fallback.
    list(APPEND VCPKG_CMAKE_CONFIGURE_OPTIONS -DHAVE_PIPE2=OFF)
endif()
