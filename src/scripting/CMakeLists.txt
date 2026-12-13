option(ENABLE_PYTHON_SCRIPTING "Enable embedded Python scripting" ON)

add_library(CemuScripting
	GuestMemory.cpp
	GuestMemory.h
	MeshProjector.cpp
	MeshProjector.h
	ScriptFast.cpp
	ScriptFast.h
	ScriptFastGuest.cpp
	ScriptFastGuest.h
	ScriptGui.cpp
	ScriptGui.h
	Scripting.cpp
	Scripting.h
)
set_property(TARGET CemuScripting PROPERTY MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
target_include_directories(CemuScripting PUBLIC ".." PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/..")
target_link_libraries(CemuScripting PRIVATE CemuCommon)
cemu_use_precompiled_header(CemuScripting)

if(ENABLE_PYTHON_SCRIPTING)
	find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter Development.Embed)
	execute_process(
		COMMAND "${Python3_EXECUTABLE}" -X utf8 -c "import sys; print(sys.base_prefix)"
		OUTPUT_VARIABLE CEMU_PYTHON_HOME
		ENCODING UTF-8
		OUTPUT_STRIP_TRAILING_WHITESPACE
		COMMAND_ERROR_IS_FATAL ANY
	)
	# bootstrap.py goes into Bootstrap.h as a byte array (see Bootstrap.h.in), 32 bytes a line
	file(READ "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap.py" CEMU_SCRIPTING_BOOTSTRAP_BYTES HEX)
	string(REGEX REPLACE "([0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f])" "\\1\n"
		CEMU_SCRIPTING_BOOTSTRAP_BYTES "${CEMU_SCRIPTING_BOOTSTRAP_BYTES}")
	string(REGEX REPLACE "([0-9a-f][0-9a-f])" "0x\\1," CEMU_SCRIPTING_BOOTSTRAP_BYTES "${CEMU_SCRIPTING_BOOTSTRAP_BYTES}")
	set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/bootstrap.py")
	configure_file(Bootstrap.h.in "${CMAKE_CURRENT_BINARY_DIR}/Bootstrap.h" @ONLY)
	configure_file(PythonConfig.h.in "${CMAKE_CURRENT_BINARY_DIR}/PythonConfig.h" @ONLY)
	target_compile_definitions(CemuScripting PRIVATE CEMU_HAS_PYTHON=1)
	target_link_libraries(CemuScripting PRIVATE Python3::Python)
	if(WIN32)
		# python.org installers ship release binaries only: Debug builds of Cemu use them too (Scripting.cpp includes
		# Python.h without _DEBUG, so pyconfig.h neither asks for python3XY_d.lib nor turns on Py_DEBUG).
		# (The empty entry falls back to the configuration-less location when FindPython found only one library.)
		set_property(TARGET Python3::Python PROPERTY MAP_IMPORTED_CONFIG_DEBUG "Release;")
		# Cemu.exe links python3XY.dll directly, so Windows will not start it unless that DLL is next to the exe or on
		# PATH. CemuBin copies these next to Cemu.exe after every build (src/CMakeLists.txt).
		execute_process(
			COMMAND "${Python3_EXECUTABLE}" -X utf8 -c
				"import sys, os; d = sys.base_prefix; v = 'python%d%d.dll' % sys.version_info[:2]; print(';'.join(os.path.join(d, n) for n in (v, 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll') if os.path.isfile(os.path.join(d, n))))"
			OUTPUT_VARIABLE CEMU_PYTHON_RUNTIME_FILES
			ENCODING UTF-8
			OUTPUT_STRIP_TRAILING_WHITESPACE
			COMMAND_ERROR_IS_FATAL ANY
		)
		file(TO_CMAKE_PATH "${CEMU_PYTHON_RUNTIME_FILES}" CEMU_PYTHON_RUNTIME_FILES)
		if(NOT CEMU_PYTHON_RUNTIME_FILES MATCHES "python[0-9]+\\.dll")
			message(FATAL_ERROR "No python3XY.dll in ${CEMU_PYTHON_HOME}: use a regular (not embeddable or Store) Python install, or -DENABLE_PYTHON_SCRIPTING=OFF")
		endif()
		set(CEMU_PYTHON_RUNTIME_FILES "${CEMU_PYTHON_RUNTIME_FILES}" CACHE INTERNAL "Python DLLs copied next to Cemu.exe")
	endif()
else()
	unset(CEMU_PYTHON_RUNTIME_FILES CACHE)
endif()
