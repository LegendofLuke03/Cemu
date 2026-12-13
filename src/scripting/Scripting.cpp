#include "scripting/Scripting.h"
#include "scripting/GuestMemory.h"
#include "scripting/ScriptFast.h"
#include "scripting/ScriptFastGuest.h"
#include "scripting/ScriptGui.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cmath>
#include <cstring>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <thread>
#include <unordered_map>

#ifdef CEMU_HAS_PYTHON
#define PY_SSIZE_T_CLEAN
#if defined(_MSC_VER) && defined(_DEBUG)
// pyconfig.h links python3XY_d.lib and turns on Py_DEBUG (a different ABI) under _DEBUG; python.org installs only ship
// the release runtime, which Debug builds of Cemu use too (CMake maps Python3::Python's Debug config to Release).
#undef _DEBUG
#include <Python.h>
#define _DEBUG
#else
#include <Python.h>
#endif
#include "scripting/Bootstrap.h"
#include "scripting/PythonConfig.h"
#include "Cafe/CafeSystem.h"
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
#endif

namespace Scripting
{
void ReleasePointer(uint64_t owner); // 0 releases any script's capture
namespace
{
std::atomic<uint64_t> s_pointerOwner{0}; // script that captured the mouse (overlay.capture_mouse)
}
namespace
{
struct ScriptRecord
{
	ScriptStatus status;
	std::shared_ptr<std::atomic_bool> cancelled = std::make_shared<std::atomic_bool>(false);
};
struct Command
{
	uint64_t id;
	bool start;
};
struct Pad
{
	ControllerState observed;
	ControllerState physical;       // the device's state before any script override
	ControllerState overrideState;
	uint64_t owner = 0;
	uint32_t previousButtons = 0;
	bool wasOverridden = false;
};

std::mutex s_stateMutex;
std::mutex s_runtimeMutex;
std::mutex s_padMutex;
std::map<uint64_t, ScriptRecord> s_scripts;
// Folder-panel toggles: normalized path -> id of the current/most recent run.
std::map<std::filesystem::path, uint64_t> s_enabled;
std::deque<Command> s_commands;
std::deque<std::string> s_log;
std::array<Pad, 2> s_pads;
std::atomic<ProControllerProvider> s_proProvider{nullptr};
std::atomic<uint64_t> s_proBlockOwner{0};     // script holding Pro/Classic input neutral
std::array<uint32_t, 7> s_proPrevious{};   // for pressed/released edges per WPAD channel
std::filesystem::path s_packagePath;
uint64_t s_nextId = 1;
std::atomic_uint64_t s_frame{0};
// Code-hook snapshots (see Scripting.h). OnCodeHook runs on the PPC thread mid-frame.
// A patch hook adds float offsets to one object's fields when the hooked instruction runs with
// that object in register `reg` (e.g. a collider at cCcS::Set, before the collision checks).
struct FloatPatch
{
	std::vector<std::pair<uint32_t, float>> adds; // (offset from the object, delta)
	std::vector<std::pair<uint32_t, uint16_t>> halves; // absolute 16-bit writes (e.g. s16 angles)
	std::vector<float> written;                   // values this patch last wrote
	bool applied = false;
	bool absolute = false;                        // write the values as given instead of adding
};
void RevertPatch(uint32_t object, const FloatPatch& patch);
struct CodeHook
{
	uint64_t id = 0;
	uint64_t owner = 0;
	uint32_t address = 0;
	int reg = -1;                                 // >= 0: a patch hook keyed on this register
	std::map<uint32_t, FloatPatch> patches;
	std::vector<std::pair<uint32_t, uint32_t>> ranges;
	std::vector<char> data;
	uint64_t hits = 0;
	uint64_t frame = 0;
	bool valid = false;
};
inline constexpr size_t kMaxHookBytes = 1u << 20;
inline constexpr size_t kMaxHooks = 64;
std::mutex s_hookMutex;
std::vector<CodeHook> s_hooks;
uint64_t s_nextHookId = 1;
CodeHookBackend s_hookBackend;
// The renderer reads the overlay on its own thread: publish whole immutable snapshots.
std::mutex s_overlayMutex;
std::shared_ptr<const std::vector<OverlayCommand>> s_overlay = std::make_shared<const std::vector<OverlayCommand>>();

void PublishOverlay(std::shared_ptr<const std::vector<OverlayCommand>> commands)
{
	std::lock_guard lock(s_overlayMutex);
	s_overlay = std::move(commands);
}

void ClearOverlay()
{
	PublishOverlay(std::make_shared<const std::vector<OverlayCommand>>());
}

// Images loaded by scripts. Published commands hold their own reference, so the renderer never needs
// this table and a freed image is only destroyed when the last drawing that names it is gone.
struct LoadedImage
{
	uint64_t owner = 0;
	std::shared_ptr<const OverlayImage> image;
};
std::mutex s_imageMutex;
std::unordered_map<uint64_t, LoadedImage> s_images;
std::map<uint64_t, OverlayImageUsage> s_imageUsage; // per owner
uint64_t s_nextImageId = 1;

// owner 0 releases every script's images.
void ClearImages(uint64_t owner)
{
	std::vector<LoadedImage> released; // destroyed after the lock is gone
	std::lock_guard lock(s_imageMutex);
	for (auto it = s_images.begin(); it != s_images.end();)
	{
		if (owner && it->second.owner != owner)
		{
			++it;
			continue;
		}
		released.push_back(std::move(it->second));
		it = s_images.erase(it);
	}
	if (owner)
		s_imageUsage.erase(owner);
	else
		s_imageUsage.clear();
}

std::mutex s_meshMutex;
// One scene per script (owner = script id); scripts never overwrite each other's meshes.
std::map<uint64_t, std::shared_ptr<const MeshScene>> s_meshes;
std::shared_ptr<const MeshScenes> s_meshList = std::make_shared<const MeshScenes>();
const std::shared_ptr<const MeshScene> s_emptyMesh = std::make_shared<const MeshScene>();

void PublishMeshesLocked()
{
	auto list = std::make_shared<MeshScenes>();
	list->reserve(s_meshes.size());
	for (const auto& entry : s_meshes)
		list->push_back(entry.second);
	s_meshList = std::move(list);
}

// Copy-on-write update of one script's published mesh scene.
template<typename F>
void UpdateMesh(uint64_t owner, F&& update)
{
	std::lock_guard lock(s_meshMutex);
	const auto it = s_meshes.find(owner);
	auto scene = it != s_meshes.end() ? std::make_shared<MeshScene>(*it->second) : std::make_shared<MeshScene>();
	scene->owner = owner;
	update(*scene);
	s_meshes[owner] = std::move(scene);
	PublishMeshesLocked();
}

// owner 0 clears every script's scene.
void ClearMesh(uint64_t owner)
{
	std::lock_guard lock(s_meshMutex);
	if (owner)
		s_meshes.erase(owner);
	else
		s_meshes.clear();
	PublishMeshesLocked();
}

void Log(std::string text)
{
	std::lock_guard lock(s_stateMutex);
	// Bound both message count and individual message length, even for print loops.
	constexpr size_t maxMessageBytes = 16384;
	if (text.size() > maxMessageBytes)
		text = text.substr(0, maxMessageBytes) + "\n[output truncated]\n";
	if (s_log.size() == 1024)
		s_log.pop_front();
	s_log.push_back(std::move(text));
}

void ClearController(uint64_t owner)
{
	ReleasePointer(owner);          // a stopped script's mouse capture ends with its controller override
	std::lock_guard lock(s_padMutex);
	for (auto& pad : s_pads)
		if (!owner || pad.owner == owner)
			pad.owner = 0;
	uint64_t blocker = owner;
	if (!owner)
		s_proBlockOwner.store(0);
	else
		s_proBlockOwner.compare_exchange_strong(blocker, 0);
}

#ifdef CEMU_HAS_PYTHON
bool s_pythonReady = false;
bool s_pythonFailed = false;
std::filesystem::path s_appliedPackagePath;

// A host path as UTF-8 with its native separators. path.string() would use the ANSI code page on Windows, which
// cannot hold every folder name; Python takes UTF-8 for "s" arguments and PyUnicode_FromString everywhere.
std::string PathUtf8(const std::filesystem::path& path)
{
	const std::u8string text = path.u8string();
	return std::string(text.begin(), text.end());
}

// Puts the scripts folder at the front of sys.path; called with the GIL and the
// runtime mutex held, so a folder chosen later applies on the next frame.
void ApplyPackagePath()
{
	if (s_packagePath.empty() || s_packagePath == s_appliedPackagePath)
		return;
	PyObject* path = PyUnicode_FromString(PathUtf8(s_packagePath).c_str());
	if (path)
	{
		PyObject* sysPath = PySys_GetObject("path");
		if (sysPath && PySequence_Contains(sysPath, path) == 0)
			PyList_Insert(sysPath, 0, path);
		Py_DECREF(path);
	}
	PyErr_Clear();
	s_appliedPackagePath = s_packagePath;
}
PyObject* s_bootstrap = nullptr;
PyObject* s_cancelledException = nullptr;
thread_local bool t_executing = false;
thread_local bool t_cleanup = false;
thread_local uint64_t t_scriptId = 0;
thread_local std::shared_ptr<std::atomic_bool> t_cancelled;
thread_local std::chrono::steady_clock::time_point t_deadline;

// The frame budget (250 ms) and Stop are enforced by a watchdog thread, not a line tracer: with a trace function set,
// CPython 3.11 leaves its specialised fast paths and calls into C on every line (a script ran ~3.7x slower). When
// the slice runs too long, or the script is stopped, the watchdog takes the GIL (the eval loop hands it over every
// switch interval) and raises the exception in the script's thread at its next bytecode.
struct Watch
{
	std::mutex mutex;
	std::condition_variable wake;
	bool armed = false, fired = false, cleanup = false, started = false;
	int untimed = 0;                 // inside Cemu work that does not count (installing a code hook ...)
	unsigned long thread = 0;
	uint64_t generation = 0;
	std::chrono::steady_clock::time_point deadline;
	std::shared_ptr<std::atomic_bool> cancelled;
};
Watch s_watch;

// The render thread's cost of the script meshes last frame (LatteOverlay), for overlay.mesh_stats().
std::mutex s_meshTimingMutex;
float s_meshProjectMs = 0, s_meshDrawMs = 0;
uint32_t s_meshPrimitives = 0, s_meshFrames = 0, s_meshReused = 0;

void WatchLoop()
{
	std::unique_lock lock(s_watch.mutex);
	for (;;)
	{
		if (!s_watch.armed || s_watch.fired)
		{
			s_watch.wake.wait(lock);
			continue;
		}
		s_watch.wake.wait_for(lock, std::chrono::milliseconds(2));
		if (!s_watch.armed || s_watch.fired)
			continue;
		const bool stopped = !s_watch.cleanup && s_watch.cancelled && s_watch.cancelled->load(std::memory_order_relaxed);
		if (!stopped && (s_watch.untimed > 0 || std::chrono::steady_clock::now() <= s_watch.deadline))
			continue;
		s_watch.fired = true;
		const uint64_t generation = s_watch.generation;
		const unsigned long thread = s_watch.thread;
		lock.unlock();
		const auto gil = PyGILState_Ensure();      // never while holding the watch lock (the script holds the GIL there)
		lock.lock();
		// Asked again with the GIL: untimed Cemu work may have moved the deadline while this thread waited for it.
		const bool still = stopped || (s_watch.untimed == 0 && std::chrono::steady_clock::now() > s_watch.deadline);
		if (s_watch.armed && s_watch.generation == generation && still)
		{
			PyObject* type = stopped ? s_cancelledException : PyExc_TimeoutError;
			PyThreadState_SetAsyncExc(thread, type);
		}
		else if (s_watch.armed && s_watch.generation == generation)
			s_watch.fired = false;
		lock.unlock();
		PyGILState_Release(gil);
		lock.lock();
	}
}

void ArmWatch(std::shared_ptr<std::atomic_bool> cancelled, bool cleanup)
{
	std::lock_guard lock(s_watch.mutex);
	if (!s_watch.started)
	{
		std::thread(WatchLoop).detach();
		s_watch.started = true;
	}
	s_watch.armed = true;
	s_watch.fired = false;
	s_watch.cleanup = cleanup;
	s_watch.thread = PyThread_get_thread_ident();
	s_watch.generation++;
	s_watch.deadline = t_deadline;
	s_watch.cancelled = std::move(cancelled);
	s_watch.wake.notify_one();
}

// Called with the GIL held: an exception the watchdog raised too late for the slice must not reach the next one.
void DisarmWatch()
{
	std::lock_guard lock(s_watch.mutex);
	if (s_watch.armed && s_watch.fired)
		PyThreadState_SetAsyncExc(s_watch.thread, nullptr);
	s_watch.armed = false;
	s_watch.cancelled.reset();
}

// While one lives, the watchdog does not count time (Cemu's own work called from a script).
struct Untimed
{
	std::chrono::steady_clock::time_point start = std::chrono::steady_clock::now();
	Untimed()
	{
		std::lock_guard lock(s_watch.mutex);
		s_watch.untimed++;
	}
	~Untimed();
};

void ExtendDeadline(std::chrono::steady_clock::duration extra)
{
	t_deadline += extra;
	std::lock_guard lock(s_watch.mutex);
	if (s_watch.armed)
		s_watch.deadline = t_deadline;
}

Untimed::~Untimed()
{
	ExtendDeadline(std::chrono::steady_clock::now() - start);
	std::lock_guard lock(s_watch.mutex);
	s_watch.untimed--;
}

// Installing or removing a code hook drops all recompiled code (see ScriptCodeHooks.cpp), which can take longer
// than a script's whole frame budget. That is Cemu's work, not the script's: give the time back.
bool InstallHookUntimed(uint32_t address, int64_t expected, std::string& error)
{
	Untimed untimed;
	return s_hookBackend.install(address, expected, error);
}

bool RequireExecution()
{
	if (!t_executing)
	{
		PyErr_SetString(PyExc_RuntimeError, "Cemu API calls must run in the script's frame callback, not a background thread");
		return false;
	}
	return true;
}

PyObject* BeginExecution(PyObject*, PyObject* args)
{
	unsigned long long id;
	int cleanup = 0;
	if (!PyArg_ParseTuple(args, "Kp", &id, &cleanup))
		return nullptr;
	{
		std::lock_guard lock(s_stateMutex);
		auto it = s_scripts.find(id);
		if (it == s_scripts.end())
		{
			PyErr_SetString(PyExc_RuntimeError, "Unknown script");
			return nullptr;
		}
		t_cancelled = it->second.cancelled;
	}
	t_scriptId = id;
	t_cleanup = cleanup != 0;
	t_deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(250);
	t_executing = true;
	ArmWatch(t_cancelled, t_cleanup);
	Py_RETURN_NONE;
}

PyObject* EndExecution(PyObject*, PyObject*)
{
	DisarmWatch();
	t_executing = false;
	t_scriptId = 0;
	t_cancelled.reset();
	Py_RETURN_NONE;
}

PyObject* SetStatus(PyObject*, PyObject* args)
{
	unsigned long long id;
	const char* state;
	const char* error;
	if (!PyArg_ParseTuple(args, "Kss", &id, &state, &error))
		return nullptr;
	std::lock_guard lock(s_stateMutex);
	if (auto it = s_scripts.find(id); it != s_scripts.end())
	{
		it->second.status.state = state;
		it->second.status.error = error;
	}
	Py_RETURN_NONE;
}

PyObject* NativeLog(PyObject*, PyObject* value)
{
	Py_ssize_t length;
	const char* text = PyUnicode_AsUTF8AndSize(value, &length);
	if (!text)
		return nullptr;
	Log(std::string(text, static_cast<size_t>(std::min<Py_ssize_t>(length, 16384))));
	Py_RETURN_NONE;
}

bool Address(PyObject* value, uint32_t& address)
{
	if (!PyLong_Check(value) || PyBool_Check(value))
	{
		PyErr_SetString(PyExc_TypeError, "Address must be a 32-bit unsigned integer");
		return false;
	}
	const auto number = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return false;
	if (number > UINT32_MAX)
	{
		PyErr_SetString(PyExc_OverflowError, "Address is outside the 32-bit Wii U address space");
		return false;
	}
	address = static_cast<uint32_t>(number);
	return true;
}

constexpr Py_ssize_t kMaxTransfer = 16 * 1024 * 1024;

PyObject* ReadBytes(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* addressValue;
	Py_ssize_t size;
	uint32_t address;
	if (!PyArg_ParseTuple(args, "On", &addressValue, &size) || !Address(addressValue, address))
		return nullptr;
	if (size < 0 || size > kMaxTransfer)
	{
		PyErr_SetString(PyExc_ValueError, "Read size must be between 0 and 16 MiB");
		return nullptr;
	}
	PyObject* result = PyBytes_FromStringAndSize(nullptr, size);
	if (!result)
		return nullptr;
	std::string error;
	if (!GuestMemory::Read(address, PyBytes_AS_STRING(result), static_cast<size_t>(size), error))
	{
		Py_DECREF(result);
		PyErr_SetString(PyExc_ValueError, error.c_str());
		return nullptr;
	}
	return result;
}

// memory.read_many(addresses, size) -> [bytes or None]: one call for many reads (size: one int for all, or one per
// address). Unreadable addresses give None instead of an error, so scripts can batch pointer chasing.
PyObject* ReadMany(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* addressesValue;
	PyObject* sizesValue;
	if (!PyArg_ParseTuple(args, "OO", &addressesValue, &sizesValue))
		return nullptr;
	PyObject* addresses = PySequence_Fast(addressesValue, "addresses must be a sequence");
	if (!addresses)
		return nullptr;
	const Py_ssize_t count = PySequence_Fast_GET_SIZE(addresses);
	PyObject* sizes = nullptr;
	Py_ssize_t oneSize = -1;
	if (PyLong_Check(sizesValue))
		oneSize = PyLong_AsSsize_t(sizesValue);
	else if (!(sizes = PySequence_Fast(sizesValue, "size must be an int or a sequence")))
	{
		Py_DECREF(addresses);
		return nullptr;
	}
	if (PyErr_Occurred() || count > 65536 || (sizes && PySequence_Fast_GET_SIZE(sizes) != count))
	{
		if (!PyErr_Occurred())
			PyErr_SetString(PyExc_ValueError, "read_many: at most 65536 addresses, and one size per address");
		Py_DECREF(addresses);
		Py_XDECREF(sizes);
		return nullptr;
	}
	PyObject* result = PyList_New(count);
	Py_ssize_t total = 0;
	for (Py_ssize_t i = 0; result && i < count; ++i)
	{
		uint32_t address;
		if (!Address(PySequence_Fast_GET_ITEM(addresses, i), address))
		{
			if (!PyErr_ExceptionMatches(PyExc_OverflowError))
			{
				Py_CLEAR(result);
				break;
			}
			PyErr_Clear();
			address = 0;
		}
		const Py_ssize_t size = sizes ? PyLong_AsSsize_t(PySequence_Fast_GET_ITEM(sizes, i)) : oneSize;
		if (PyErr_Occurred() || size < 0 || size > 65536 || (total += size) > kMaxTransfer)
		{
			if (!PyErr_Occurred())
				PyErr_SetString(PyExc_ValueError, "read_many: sizes 0 to 64 KiB, 16 MiB in all");
			Py_CLEAR(result);
			break;
		}
		PyObject* item = nullptr;
		if (address && GuestMemory::IsAccessible(address, static_cast<size_t>(size)))
		{
			item = PyBytes_FromStringAndSize(nullptr, size);
			std::string error;
			if (item && !GuestMemory::Read(address, PyBytes_AS_STRING(item), static_cast<size_t>(size), error))
				Py_CLEAR(item);
		}
		if (!item)
		{
			PyErr_Clear();
			item = Py_NewRef(Py_None);
		}
		PyList_SET_ITEM(result, i, item);
	}
	Py_DECREF(addresses);
	Py_XDECREF(sizes);
	return result;
}

// memory.read_u32_many(addresses) -> [int]: big-endian words, 0 where unreadable (null pointers chase to 0).
PyObject* ReadU32Many(PyObject*, PyObject* addressesValue)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* addresses = PySequence_Fast(addressesValue, "addresses must be a sequence");
	if (!addresses)
		return nullptr;
	const Py_ssize_t count = PySequence_Fast_GET_SIZE(addresses);
	if (count > 65536)
	{
		Py_DECREF(addresses);
		PyErr_SetString(PyExc_ValueError, "read_u32_many: at most 65536 addresses");
		return nullptr;
	}
	PyObject* result = PyList_New(count);
	for (Py_ssize_t i = 0; result && i < count; ++i)
	{
		uint32_t address, value = 0;
		if (!Address(PySequence_Fast_GET_ITEM(addresses, i), address))
		{
			if (!PyErr_ExceptionMatches(PyExc_OverflowError))
			{
				Py_CLEAR(result);
				break;
			}
			PyErr_Clear();
			address = 0;
		}
		uint8_t bytes[4];
		std::string error;
		if (address && GuestMemory::IsAccessible(address, 4) && GuestMemory::Read(address, bytes, 4, error))
			value = (uint32_t(bytes[0]) << 24) | (uint32_t(bytes[1]) << 16) | (uint32_t(bytes[2]) << 8) | bytes[3];
		PyObject* item = PyLong_FromUnsignedLong(value);
		if (!item)
		{
			Py_CLEAR(result);
			break;
		}
		PyList_SET_ITEM(result, i, item);
	}
	Py_DECREF(addresses);
	return result;
}

// ---------------------------------------------------------------------------------------- cemu.fast
bool Doubles(PyObject* value, double* out, Py_ssize_t most, Py_ssize_t& count)
{
	PyObject* items = PySequence_Fast(value, "expected a sequence of numbers");
	if (!items)
		return false;
	count = std::min(PySequence_Fast_GET_SIZE(items), most);
	for (Py_ssize_t i = 0; i < count; ++i)
		out[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(items, i));
	Py_DECREF(items);
	return !PyErr_Occurred();
}

// fast.shape_geometry(items, fill) -> (lines bytes, [lines per item], triangles bytes, [triangles per item]); items:
// (kind, 12-number matrix, sizes) as ScriptFast::Shape; float32 in this machine's byte order (array("f").frombytes).
PyObject* FastShapeGeometry(PyObject*, PyObject* args)
{
	PyObject* itemsValue;
	int fill = 0;
	if (!PyArg_ParseTuple(args, "O|p", &itemsValue, &fill))
		return nullptr;
	PyObject* items = PySequence_Fast(itemsValue, "items must be a sequence");
	if (!items)
		return nullptr;
	const Py_ssize_t count = PySequence_Fast_GET_SIZE(items);
	std::vector<float> lines, triangles;
	PyObject* lineCounts = PyList_New(count);
	PyObject* triangleCounts = PyList_New(count);
	bool ok = lineCounts && triangleCounts;
	for (Py_ssize_t i = 0; ok && i < count; ++i)
	{
		PyObject* item = PySequence_Fast_GET_ITEM(items, i);
		int kind;
		PyObject *matrix, *sizes;
		ScriptFast::Shape shape;
		Py_ssize_t got = 0, gotSizes = 0;
		if (!PyArg_ParseTuple(item, "iOO", &kind, &matrix, &sizes) || kind < 0 || kind > 3 ||
			!Doubles(matrix, shape.m, 12, got) || got != 12 || !Doubles(sizes, shape.p, 7, gotSizes))
		{
			if (!PyErr_Occurred())
				PyErr_SetString(PyExc_ValueError, "shape_geometry: items are (kind 0-3, 12-number matrix, sizes)");
			ok = false;
			break;
		}
		shape.kind = static_cast<ScriptFast::ShapeKind>(kind);
		PyList_SET_ITEM(lineCounts, i, PyLong_FromUnsignedLong(ScriptFast::ShapeLines(shape, lines)));
		PyList_SET_ITEM(triangleCounts, i, PyLong_FromUnsignedLong(fill ? ScriptFast::ShapeTriangles(shape, triangles) : 0));
	}
	Py_DECREF(items);
	if (!ok)
	{
		Py_XDECREF(lineCounts);
		Py_XDECREF(triangleCounts);
		return nullptr;
	}
	// An empty vector's data() may be null, which y# turns into None: always hand it a real pointer.
	static const char kNothing[1] = {};
	const char* lineData = lines.empty() ? kNothing : reinterpret_cast<const char*>(lines.data());
	const char* triangleData = triangles.empty() ? kNothing : reinterpret_cast<const char*>(triangles.data());
	return Py_BuildValue("(y#Ny#N)", lineData, static_cast<Py_ssize_t>(lines.size() * sizeof(float)), lineCounts,
		triangleData, static_cast<Py_ssize_t>(triangles.size() * sizeof(float)), triangleCounts);
}

constexpr const char* kTriangleIndex = "cemu.fast.TriangleIndex";

ScriptFast::TriangleIndex* TriangleIndexOf(PyObject* capsule)
{
	return static_cast<ScriptFast::TriangleIndex*>(PyCapsule_GetPointer(capsule, kTriangleIndex));
}

// fast.tris_new(cell metres) -> a triangle index (freed with the last reference).
PyObject* FastTrisNew(PyObject*, PyObject* args)
{
	double cell = 16.0;
	if (!PyArg_ParseTuple(args, "|d", &cell))
		return nullptr;
	auto* index = new ScriptFast::TriangleIndex(static_cast<float>(cell));
	return PyCapsule_New(index, kTriangleIndex, [](PyObject* capsule) {
		delete static_cast<ScriptFast::TriangleIndex*>(PyCapsule_GetPointer(capsule, kTriangleIndex));
	});
}

// fast.tris_set(index, id, float32 buffer of x y z x y z x y z triangles): replaces set `id`.
PyObject* FastTrisSet(PyObject*, PyObject* args)
{
	PyObject* capsule;
	long long id;
	Py_buffer view{};
	if (!PyArg_ParseTuple(args, "OLy*", &capsule, &id, &view))
		return nullptr;
	auto* index = TriangleIndexOf(capsule);
	if (index)
	{
		const size_t triangles = static_cast<size_t>(view.len) / (9 * sizeof(float));
		Py_BEGIN_ALLOW_THREADS
		index->Set(id, static_cast<const float*>(view.buf), triangles);
		Py_END_ALLOW_THREADS
	}
	PyBuffer_Release(&view);
	if (!index)
		return nullptr;
	Py_RETURN_NONE;
}

PyObject* FastTrisDrop(PyObject*, PyObject* args)
{
	PyObject* capsule;
	long long id;
	if (!PyArg_ParseTuple(args, "OL", &capsule, &id))
		return nullptr;
	auto* index = TriangleIndexOf(capsule);
	if (!index)
		return nullptr;
	index->Drop(id);
	Py_RETURN_NONE;
}

PyObject* FastTrisCount(PyObject*, PyObject* args)
{
	PyObject* capsule;
	long long id;
	if (!PyArg_ParseTuple(args, "OL", &capsule, &id))
		return nullptr;
	auto* index = TriangleIndexOf(capsule);
	if (!index)
		return nullptr;
	return PyLong_FromSize_t(index->Count(id));
}

// fast.tris_hits(index, [(ax, ay, az, bx, by, bz), ...]) -> [bool]: whether a triangle crosses each segment.
PyObject* FastTrisHits(PyObject*, PyObject* args)
{
	PyObject* capsule;
	PyObject* segmentsValue;
	if (!PyArg_ParseTuple(args, "OO", &capsule, &segmentsValue))
		return nullptr;
	auto* index = TriangleIndexOf(capsule);
	if (!index)
		return nullptr;
	PyObject* segments = PySequence_Fast(segmentsValue, "segments must be a sequence");
	if (!segments)
		return nullptr;
	const Py_ssize_t count = PySequence_Fast_GET_SIZE(segments);
	std::vector<double> ends(static_cast<size_t>(count) * 6);
	for (Py_ssize_t i = 0; i < count; ++i)
	{
		Py_ssize_t got = 0;
		if (!Doubles(PySequence_Fast_GET_ITEM(segments, i), ends.data() + 6 * i, 6, got) || got != 6)
		{
			if (!PyErr_Occurred())
				PyErr_SetString(PyExc_ValueError, "tris_hits: segments are 6 numbers");
			Py_DECREF(segments);
			return nullptr;
		}
	}
	Py_DECREF(segments);
	std::vector<char> hits(static_cast<size_t>(count));
	Py_BEGIN_ALLOW_THREADS
	for (Py_ssize_t i = 0; i < count; ++i)
		hits[i] = index->Hits(ends.data() + 6 * i, ends.data() + 6 * i + 3) ? 1 : 0;
	Py_END_ALLOW_THREADS
	PyObject* result = PyList_New(count);
	for (Py_ssize_t i = 0; result && i < count; ++i)
		PyList_SET_ITEM(result, i, Py_NewRef(hits[i] ? Py_True : Py_False));
	return result;
}

// The BotW readers of ScriptFastGuest read guest memory through this.
class GuestMemoryReader final : public ScriptFast::Guest
{
public:
	bool Accessible(uint32_t address, size_t size) const override { return GuestMemory::IsAccessible(address, size); }
	bool Read(uint32_t address, void* out, size_t size) const override
	{
		std::string error;
		return GuestMemory::Read(address, out, size, error);
	}
};

bool Nine(PyObject* columnsValue, PyObject* translationValue, double columns[9], double translation[3])
{
	Py_ssize_t got = 0, gotT = 0;
	if (!Doubles(columnsValue, columns, 9, got) || got != 9 || !Doubles(translationValue, translation, 3, gotT) || gotT != 3)
	{
		if (!PyErr_Occurred())
			PyErr_SetString(PyExc_ValueError, "expected 9 column numbers and 3 translation numbers");
		return false;
	}
	return true;
}

PyObject* FloatBytes(const std::vector<float>& values)
{
	return PyBytes_FromStringAndSize(values.empty() ? "" : reinterpret_cast<const char*>(values.data()),
		static_cast<Py_ssize_t>(values.size() * sizeof(float)));
}

PyObject* WordBytes(const std::vector<uint32_t>& values)
{
	return PyBytes_FromStringAndSize(values.empty() ? "" : reinterpret_cast<const char*>(values.data()),
		static_cast<Py_ssize_t>(values.size() * sizeof(uint32_t)));
}

// fast.mesh_triangles(shape, columns 9, translation 3, materials) -> (float32 triangles, uint32 words) or None
// (botw.livecollision.mesh_triangles; both in this machine's byte order).
PyObject* FastMeshTriangles(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* shapeValue;
	PyObject *columnsValue, *translationValue;
	int materials = 1;
	uint32_t shape;
	double columns[9], translation[3];
	if (!PyArg_ParseTuple(args, "OOO|p", &shapeValue, &columnsValue, &translationValue, &materials)
		|| !Address(shapeValue, shape) || !Nine(columnsValue, translationValue, columns, translation))
		return nullptr;
	std::vector<float> triangles;
	std::vector<uint32_t> words;
	bool ok;
	Py_BEGIN_ALLOW_THREADS
	ok = ScriptFast::MeshTriangles(GuestMemoryReader(), shape, columns, translation, materials != 0, triangles, words);
	Py_END_ALLOW_THREADS
	if (!ok)
		Py_RETURN_NONE;
	return Py_BuildValue("(NN)", FloatBytes(triangles), WordBytes(words));
}

// fast.botw_actors(proc manager address, matrix offset, hash path, {vtable: [path, ...]}) ->
// [(address, x, y, z, vtable, name, hash or None, (bodies ...))] (botw.actors.procs + refresh).
PyObject* FastBotwActors(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long manager, offset;
	PyObject *hashValue, *pathsValue;
	if (!PyArg_ParseTuple(args, "kkOO!", &manager, &offset, &hashValue, &PyDict_Type, &pathsValue))
		return nullptr;
	std::vector<uint32_t> hashPath;
	PyObject* hashItems = PySequence_Fast(hashValue, "hash path must be a sequence");
	if (!hashItems)
		return nullptr;
	for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(hashItems); ++i)
		hashPath.push_back(static_cast<uint32_t>(PyLong_AsUnsignedLong(PySequence_Fast_GET_ITEM(hashItems, i))));
	Py_DECREF(hashItems);
	ScriptFast::BodyPaths bodyPaths;
	PyObject *key, *value;
	Py_ssize_t position = 0;
	while (!PyErr_Occurred() && PyDict_Next(pathsValue, &position, &key, &value))
	{
		auto& paths = bodyPaths[static_cast<uint32_t>(PyLong_AsUnsignedLong(key))];
		PyObject* pathItems = PySequence_Fast(value, "body paths must be sequences");
		if (!pathItems)
			return nullptr;
		for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(pathItems); ++i)
		{
			PyObject* offsets = PySequence_Fast(PySequence_Fast_GET_ITEM(pathItems, i), "a path is a sequence");
			if (!offsets)
			{
				Py_DECREF(pathItems);
				return nullptr;
			}
			std::vector<uint32_t> path;
			for (Py_ssize_t k = 0; k < PySequence_Fast_GET_SIZE(offsets); ++k)
				path.push_back(static_cast<uint32_t>(PyLong_AsUnsignedLong(PySequence_Fast_GET_ITEM(offsets, k))));
			Py_DECREF(offsets);
			paths.push_back(std::move(path));
		}
		Py_DECREF(pathItems);
	}
	if (PyErr_Occurred())
		return nullptr;
	std::vector<ScriptFast::ActorRow> rows;
	Py_BEGIN_ALLOW_THREADS
	rows = ScriptFast::ScanActors(GuestMemoryReader(), static_cast<uint32_t>(manager), static_cast<uint32_t>(offset),
		hashPath, bodyPaths);
	Py_END_ALLOW_THREADS
	PyObject* result = PyList_New(static_cast<Py_ssize_t>(rows.size()));
	for (size_t i = 0; result && i < rows.size(); ++i)
	{
		const auto& row = rows[i];
		PyObject* bodies = PyTuple_New(static_cast<Py_ssize_t>(row.bodies.size()));
		for (size_t k = 0; bodies && k < row.bodies.size(); ++k)
			PyTuple_SET_ITEM(bodies, k, PyLong_FromUnsignedLong(row.bodies[k]));
		PyObject* hash = row.hasHash ? PyLong_FromUnsignedLong(row.hash) : Py_NewRef(Py_None);
		PyObject* item = bodies && hash ? Py_BuildValue("(kdddks#NN)", static_cast<unsigned long>(row.address),
			static_cast<double>(row.position[0]), static_cast<double>(row.position[1]), static_cast<double>(row.position[2]),
			static_cast<unsigned long>(row.vtable), row.name.data(), static_cast<Py_ssize_t>(row.name.size()), hash, bodies)
			: nullptr;
		if (!item)
		{
			Py_XDECREF(bodies);
			Py_XDECREF(hash);
			Py_CLEAR(result);
			break;
		}
		PyList_SET_ITEM(result, i, item);
	}
	return result;
}

// fast.havok_shape(shape, columns 9, translation 3, fill) -> (float32 lines, uint32 colours, float32 triangles,
// {kind or None: lines}) (botw.actors.shape_lines / shape_fill).
PyObject* FastHavokShape(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject *shapeValue, *columnsValue, *translationValue;
	int fill = 0;
	uint32_t shape;
	double columns[9], translation[3];
	if (!PyArg_ParseTuple(args, "OOO|p", &shapeValue, &columnsValue, &translationValue, &fill)
		|| !Address(shapeValue, shape) || !Nine(columnsValue, translationValue, columns, translation))
		return nullptr;
	ScriptFast::ShapeDraw draw;
	ScriptFast::HavokShape(GuestMemoryReader(), shape, columns, translation, fill != 0, draw);
	PyObject* kinds = PyDict_New();
	for (const auto& [kind, count] : draw.kinds)
	{
		PyObject* k = kind < 0 ? Py_NewRef(Py_None) : PyLong_FromLong(kind);
		PyObject* n = PyLong_FromUnsignedLong(count);
		if (!kinds || !k || !n || PyDict_SetItem(kinds, k, n) < 0)
		{
			Py_XDECREF(k);
			Py_XDECREF(n);
			Py_XDECREF(kinds);
			return nullptr;
		}
		Py_DECREF(k);
		Py_DECREF(n);
	}
	return Py_BuildValue("(NNNN)", FloatBytes(draw.lines), WordBytes(draw.colors), FloatBytes(draw.triangles), kinds);
}

// overlay.mesh_stats() -> (project ms, draw ms, primitives, frames drawn, frames that reused the projection):
// the render thread's cost of the script meshes (not part of the script's own frame time).
PyObject* MeshStats(PyObject*, PyObject*)
{
	std::lock_guard lock(s_meshTimingMutex);
	return Py_BuildValue("(ddkkk)", static_cast<double>(s_meshProjectMs), static_cast<double>(s_meshDrawMs),
		static_cast<unsigned long>(s_meshPrimitives), static_cast<unsigned long>(s_meshFrames),
		static_cast<unsigned long>(s_meshReused));
}

PyObject* WriteBytes(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* addressValue;
	PyObject* buffer;
	uint32_t address;
	if (!PyArg_ParseTuple(args, "OO", &addressValue, &buffer) || !Address(addressValue, address))
		return nullptr;
	Py_buffer view{};
	if (PyObject_GetBuffer(buffer, &view, PyBUF_CONTIG_RO) != 0)
		return nullptr;
	if (view.len > kMaxTransfer)
	{
		PyBuffer_Release(&view);
		PyErr_SetString(PyExc_ValueError, "Write size must not exceed 16 MiB");
		return nullptr;
	}
	std::string error;
	const bool ok = GuestMemory::Write(address, view.buf, static_cast<size_t>(view.len), error);
	PyBuffer_Release(&view);
	if (!ok)
	{
		PyErr_SetString(PyExc_ValueError, error.c_str());
		return nullptr;
	}
	Py_RETURN_NONE;
}

PyObject* ValidAddress(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* value;
	Py_ssize_t size = 1;
	uint32_t address;
	if (!PyArg_ParseTuple(args, "O|n", &value, &size))
		return nullptr;
	if (!Address(value, address))
	{
		// A number past the 32-bit space (a pointer read from freed memory plus an offset) is simply not valid.
		if (!PyErr_ExceptionMatches(PyExc_OverflowError))
			return nullptr;
		PyErr_Clear();
		Py_RETURN_FALSE;
	}
	if (size < 0)
	{
		PyErr_SetString(PyExc_ValueError, "Size cannot be negative");
		return nullptr;
	}
	return PyBool_FromLong(GuestMemory::IsAccessible(address, static_cast<size_t>(size)));
}

PyObject* GetRegions(PyObject*, PyObject*)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* result = PyList_New(0);
	if (!result)
		return nullptr;
	for (const auto& region : GuestMemory::GetRegions())
	{
		PyObject* item = Py_BuildValue("{s:K,s:K,s:s}", "address", static_cast<unsigned long long>(region.address),
			"size", static_cast<unsigned long long>(region.size), "name", region.name.c_str());
		if (!item || PyList_Append(result, item) != 0)
		{
			Py_XDECREF(item);
			Py_DECREF(result);
			return nullptr;
		}
		Py_DECREF(item);
	}
	return result;
}

PyObject* GetGameInfo(PyObject*, PyObject*)
{
	if (!RequireExecution())
		return nullptr;
	const bool running = GuestMemory::IsTitleActive();
	return Py_BuildValue("{s:K,s:I,s:I,s:I,s:s,s:O,s:O}",
		"title_id", static_cast<unsigned long long>(running ? CafeSystem::GetForegroundTitleId() : 0),
		"version", running ? unsigned(CafeSystem::GetForegroundTitleVersion()) : 0,
		"rpx_hash", running ? CafeSystem::GetRPXHashUpdated() : 0,
		"base_rpx_hash", running ? CafeSystem::GetRPXHashBase() : 0,
		"name", running ? CafeSystem::GetForegroundTitleName().c_str() : "",
		"running", running ? Py_True : Py_False,
		"executable_hash", Py_None);
}

PyObject* FrameCount(PyObject*, PyObject*)
{
	return PyLong_FromUnsignedLongLong(s_frame.load(std::memory_order_relaxed));
}

bool Port(int port)
{
	if (port < 0 || port >= static_cast<int>(s_pads.size()))
	{
		PyErr_SetString(PyExc_ValueError, "VPAD port must be 0 or 1");
		return false;
	}
	return true;
}

PyObject* GetController(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int port = 0;
	if (!PyArg_ParseTuple(args, "|i", &port) || !Port(port))
		return nullptr;
	std::lock_guard lock(s_padMutex);
	const auto& state = s_pads[port].owner ? s_pads[port].overrideState : s_pads[port].observed;
	return Py_BuildValue("{s:I,s:I,s:I,s:f,s:f,s:f,s:f}",
		"buttons", state.buttons, "pressed", state.pressed, "released", state.released,
		"left_x", double(state.left_x), "left_y", double(state.left_y),
		"right_x", double(state.right_x), "right_y", double(state.right_y));
}

// The pad as the device reported it, before a script override replaced it (pressed/released are
// edges of the device's own buttons). Lets a script that holds the game's input neutral still read
// the player's buttons, e.g. to drive an in-game menu.
PyObject* GetPhysicalController(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int port = 0;
	if (!PyArg_ParseTuple(args, "|i", &port) || !Port(port))
		return nullptr;
	std::lock_guard lock(s_padMutex);
	const auto& state = s_pads[port].physical;
	return Py_BuildValue("{s:I,s:I,s:I,s:f,s:f,s:f,s:f}",
		"buttons", state.buttons, "pressed", state.pressed, "released", state.released,
		"left_x", double(state.left_x), "left_y", double(state.left_y),
		"right_x", double(state.right_x), "right_y", double(state.right_y));
}

// A Wii U Pro / Classic controller (WPAD channel 0-6) with VPAD button masks, or None when the
// channel has no such controller. pressed/released are edges between this script runtime's reads.
PyObject* GetProController(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int channel = 0;
	if (!PyArg_ParseTuple(args, "|i", &channel))
		return nullptr;
	if (channel < 0 || channel >= static_cast<int>(s_proPrevious.size()))
	{
		PyErr_SetString(PyExc_ValueError, "WPAD channel must be 0 to 6");
		return nullptr;
	}
	const auto provider = s_proProvider.load();
	ControllerState state;
	if (!provider || !provider(static_cast<unsigned>(channel), state))
		Py_RETURN_NONE;
	std::lock_guard lock(s_padMutex);
	auto& previous = s_proPrevious[channel];
	state.pressed = state.buttons & ~previous;
	state.released = previous & ~state.buttons;
	previous = state.buttons;
	return Py_BuildValue("{s:I,s:I,s:I,s:f,s:f,s:f,s:f}",
		"buttons", state.buttons, "pressed", state.pressed, "released", state.released,
		"left_x", double(state.left_x), "left_y", double(state.left_y),
		"right_x", double(state.right_x), "right_y", double(state.right_y));
}

// block_pro(True) holds every Wii U Pro / Classic controller neutral for the game (KPAD reads see no
// buttons or stick input) until block_pro(False) or the script stops; get_pro_state still reads them.
PyObject* BlockProController(PyObject*, PyObject* value)
{
	if (!RequireExecution())
		return nullptr;
	const int enabled = PyObject_IsTrue(value);
	if (enabled < 0)
		return nullptr;
	if (enabled)
		s_proBlockOwner.store(t_scriptId);
	else
	{
		uint64_t owner = t_scriptId;
		s_proBlockOwner.compare_exchange_strong(owner, 0);
	}
	Py_RETURN_NONE;
}

PyObject* SetController(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int port;
	PyObject* buttonValue;
	uint32_t buttons;
	float lx, ly, rx, ry;
	if (!PyArg_ParseTuple(args, "iOffff", &port, &buttonValue, &lx, &ly, &rx, &ry) ||
		!Port(port) || !Address(buttonValue, buttons))
		return nullptr;
	for (const float value : {lx, ly, rx, ry})
	{
		if (!std::isfinite(value) || value < -1.0f || value > 1.0f)
		{
			PyErr_SetString(PyExc_ValueError, "Stick axes must be finite values from -1.0 to 1.0");
			return nullptr;
		}
	}
	std::lock_guard lock(s_padMutex);
	s_pads[port].overrideState = {buttons, 0, 0, lx, ly, rx, ry};
	s_pads[port].owner = t_scriptId;
	Py_RETURN_NONE;
}

PyObject* ClearControllerState(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int port = 0;
	if (!PyArg_ParseTuple(args, "|i", &port) || !Port(port))
		return nullptr;
	std::lock_guard lock(s_padMutex);
	if (s_pads[port].owner == t_scriptId)
		s_pads[port].owner = 0;
	Py_RETURN_NONE;
}

PyObject* ClearScriptController(PyObject*, PyObject* value)
{
	const auto id = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	ClearController(id);
	Py_RETURN_NONE;
}

// Receives the bootstrap's combined per-script command lists as
// (kind, v0..v5, color, thickness, text_or_None) tuples, already validated in Python. Image commands
// continue with (v6, v7, image id).
PyObject* OverlayPublish(PyObject*, PyObject* value)
{
	PyObject* items = PySequence_Fast(value, "Overlay commands must be a sequence");
	if (!items)
		return nullptr;
	const Py_ssize_t count = PySequence_Fast_GET_SIZE(items);
	if (count < 0 || static_cast<size_t>(count) > kOverlayMaxCommands)
	{
		Py_DECREF(items);
		PyErr_SetString(PyExc_ValueError, "Too many overlay commands");
		return nullptr;
	}
	auto commands = std::make_shared<std::vector<OverlayCommand>>();
	commands->reserve(static_cast<size_t>(count));
	std::vector<std::pair<size_t, uint64_t>> images; // (command index, image id)
	for (Py_ssize_t i = 0; i < count; ++i)
	{
		OverlayCommand command;
		int kind;
		unsigned int color;
		const char* text = nullptr;
		Py_ssize_t textLength = 0;
		unsigned long long imageId = 0;
		if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(items, i), "iffffffIfz#|ffK", &kind,
			&command.v[0], &command.v[1], &command.v[2], &command.v[3], &command.v[4], &command.v[5],
			&color, &command.thickness, &text, &textLength, &command.v[6], &command.v[7], &imageId))
		{
			Py_DECREF(items);
			return nullptr;
		}
		bool valid = kind >= 0 && kind <= static_cast<int>(OverlayCommand::Kind::Image) &&
			std::isfinite(command.thickness) && command.thickness > 0.0f && command.thickness <= 64.0f &&
			textLength >= 0 && textLength <= 1024;
		for (const float component : command.v)
			valid = valid && std::isfinite(component);
		if (!valid)
		{
			Py_DECREF(items);
			PyErr_SetString(PyExc_ValueError, "Invalid overlay command");
			return nullptr;
		}
		command.kind = static_cast<OverlayCommand::Kind>(kind);
		command.color = color;
		if (text)
			command.text.assign(text, static_cast<size_t>(textLength));
		if (command.kind == OverlayCommand::Kind::Image)
			images.emplace_back(commands->size(), imageId);
		commands->push_back(std::move(command));
	}
	Py_DECREF(items);
	if (!images.empty())
	{
		size_t missing = 0;
		{
			std::lock_guard lock(s_imageMutex);
			for (const auto& [index, id] : images)
			{
				const auto it = s_images.find(id);
				if (it != s_images.end())
					(*commands)[index].image = it->second.image;
				else
					++missing;
			}
		}
		// A retained drawing may name an image its script has freed since: leave that command out.
		if (missing)
			std::erase_if(*commands, [](const OverlayCommand& command) {
				return command.kind == OverlayCommand::Kind::Image && !command.image;
			});
	}
	PublishOverlay(std::move(commands));
	Py_RETURN_NONE;
}

// overlay.load_image(width, height, rgba): copies the pixels and returns the new image's id.
PyObject* OverlayImageLoad(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int width, height;
	Py_buffer pixels{};
	if (!PyArg_ParseTuple(args, "iiy*", &width, &height, &pixels))
		return nullptr;
	constexpr int maxSide = static_cast<int>(kOverlayMaxImageSide);
	if (width < 1 || width > maxSide || height < 1 || height > maxSide)
	{
		PyBuffer_Release(&pixels);
		PyErr_Format(PyExc_ValueError, "Overlay images must be from 1 to %d pixels on each side", maxSide);
		return nullptr;
	}
	const size_t bytes = static_cast<size_t>(width) * static_cast<size_t>(height) * 4;
	if (static_cast<size_t>(pixels.len) != bytes)
	{
		const Py_ssize_t length = pixels.len;
		PyBuffer_Release(&pixels);
		PyErr_Format(PyExc_ValueError, "A %dx%d RGBA overlay image needs %zu bytes, not %zd", width, height, bytes, length);
		return nullptr;
	}
	auto overLimit = [bytes](const OverlayImageUsage& usage) {
		return usage.images >= kOverlayMaxImages || usage.bytes + bytes > kOverlayMaxImageBytes;
	};
	bool limited;
	{
		std::lock_guard lock(s_imageMutex);
		const auto it = s_imageUsage.find(t_scriptId);
		limited = overLimit(it != s_imageUsage.end() ? it->second : OverlayImageUsage{});
	}
	if (limited)
	{
		PyBuffer_Release(&pixels);
		PyErr_Format(PyExc_RuntimeError, "Overlay image limit reached (%zu images, %zu MiB of pixels per script); "
			"call overlay.free_image() on unused images", kOverlayMaxImages, kOverlayMaxImageBytes >> 20);
		return nullptr;
	}
	std::shared_ptr<OverlayImage> image;
	try
	{
		image = std::make_shared<OverlayImage>();
		const auto* source = static_cast<const uint8_t*>(pixels.buf);
		image->pixels.assign(source, source + bytes);
	}
	catch (const std::bad_alloc&)
	{
		PyBuffer_Release(&pixels);
		return PyErr_NoMemory();
	}
	PyBuffer_Release(&pixels);
	image->width = static_cast<uint32_t>(width);
	image->height = static_cast<uint32_t>(height);
	uint64_t id;
	{
		// Checked again: PyBuffer_Release above can run Python code (__release_buffer__), which may have
		// loaded images of its own since the first check.
		std::lock_guard lock(s_imageMutex);
		if (overLimit(s_imageUsage[t_scriptId]))
		{
			PyErr_Format(PyExc_RuntimeError, "Overlay image limit reached (%zu images, %zu MiB of pixels per script); "
				"call overlay.free_image() on unused images", kOverlayMaxImages, kOverlayMaxImageBytes >> 20);
			return nullptr;
		}
		id = s_nextImageId++;
		image->id = id;
		s_images.emplace(id, LoadedImage{t_scriptId, std::move(image)});
		auto& usage = s_imageUsage[t_scriptId];
		++usage.images;
		usage.bytes += bytes;
	}
	return PyLong_FromUnsignedLongLong(id);
}

// overlay.free_image(id): only the script that loaded an image can free it.
PyObject* OverlayImageFree(PyObject*, PyObject* value)
{
	if (!RequireExecution())
		return nullptr;
	const auto id = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	LoadedImage released; // destroyed after the lock is gone
	{
		std::lock_guard lock(s_imageMutex);
		const auto it = s_images.find(id);
		if (it != s_images.end() && it->second.owner == t_scriptId)
		{
			released = std::move(it->second);
			s_images.erase(it);
			auto& usage = s_imageUsage[t_scriptId];
			usage.bytes -= released.image->pixels.size();
			if (--usage.images == 0)
				s_imageUsage.erase(t_scriptId);
		}
	}
	if (!released.image)
	{
		PyErr_SetString(PyExc_ValueError, "Unknown overlay image (already freed, or loaded by another script)");
		return nullptr;
	}
	Py_RETURN_NONE;
}

PyObject* OverlayImagesRemoveOwner(PyObject*, PyObject* value)
{
	const auto owner = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	if (owner)
		ClearImages(owner);
	Py_RETURN_NONE;
}

// ---- cemu.gui: Dolphin-style script windows (see ScriptGui.h) ----

bool OptionalColor(PyObject* value, std::optional<uint32_t>& color)
{
	if (value == Py_None)
	{
		color.reset();
		return true;
	}
	if (!PyLong_Check(value) || PyBool_Check(value))
	{
		PyErr_SetString(PyExc_TypeError, "Colors are 0xAARRGGBB integers or None");
		return false;
	}
	const auto number = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred() || number > 0xFFFFFFFFull)
	{
		PyErr_Clear();
		PyErr_SetString(PyExc_ValueError, "Colors are 0xAARRGGBB integers or None");
		return false;
	}
	color = static_cast<uint32_t>(number);
	return true;
}

PyObject* GuiError(const std::string& error)
{
	PyErr_SetString(PyExc_ValueError, error.empty() ? "This widget no longer exists" : error.c_str());
	return nullptr;
}

PyObject* GuiWindow(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	const char* title;
	PyObject* bg;
	PyObject* text;
	std::optional<uint32_t> bgColor, textColor;
	if (!PyArg_ParseTuple(args, "sOO", &title, &bg, &text) || !OptionalColor(bg, bgColor) || !OptionalColor(text, textColor))
		return nullptr;
	std::string error;
	const auto id = ScriptGui::GetOrCreateWindow(t_scriptId, title, bgColor, textColor, error);
	return id ? PyLong_FromUnsignedLongLong(id) : GuiError(error);
}

PyObject* GuiEnableCanvas(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long id;
	int width, height;
	if (!PyArg_ParseTuple(args, "Kii", &id, &width, &height))
		return nullptr;
	std::string error;
	if (!ScriptGui::EnableCanvas(t_scriptId, id, width, height, error))
		return GuiError(error);
	Py_RETURN_NONE;
}

PyObject* GuiAdd(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	int kind;
	const char* label;
	PyObject* textColor;
	PyObject* bgColor;
	const char* group;
	const char* text;
	int checked;
	ScriptGui::ChildOptions options;
	if (!PyArg_ParseTuple(args, "KisOOsffps", &window, &kind, &label, &textColor, &bgColor, &group,
			&options.min, &options.max, &checked, &text) ||
		!OptionalColor(textColor, options.textColor) || !OptionalColor(bgColor, options.bgColor))
		return nullptr;
	if (kind <= static_cast<int>(ScriptGui::Kind::Window) || kind > static_cast<int>(ScriptGui::Kind::InputText))
		return GuiError("Unknown widget kind");
	options.group = group;
	options.checked = checked != 0;
	options.text = text;
	std::string error;
	const auto id = ScriptGui::AddChild(t_scriptId, window, static_cast<ScriptGui::Kind>(kind), label, options, error);
	return id ? PyLong_FromUnsignedLongLong(id) : GuiError(error);
}

PyObject* GuiTakeClicked(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long id;
	if (!PyArg_ParseTuple(args, "K", &id))
		return nullptr;
	return PyBool_FromLong(ScriptGui::TakeClicked(t_scriptId, id));
}

PyObject* GuiGet(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long id;
	const char* field;
	if (!PyArg_ParseTuple(args, "Ks", &id, &field))
		return nullptr;
	const std::string name = field;
	if (name == "value")
	{
		const auto value = ScriptGui::GetValue(t_scriptId, id);
		return value ? PyFloat_FromDouble(*value) : GuiError({});
	}
	if (name == "checked" || name == "visible")
	{
		const auto value = name == "checked" ? ScriptGui::GetChecked(t_scriptId, id) : ScriptGui::GetVisible(t_scriptId, id);
		return value ? PyBool_FromLong(*value) : GuiError({});
	}
	if (name == "text")
	{
		const auto value = ScriptGui::GetText(t_scriptId, id);
		return value ? PyUnicode_DecodeUTF8(value->data(), static_cast<Py_ssize_t>(value->size()), "replace") : GuiError({});
	}
	return GuiError("Unknown widget field");
}

PyObject* GuiSet(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long id;
	const char* field;
	PyObject* value;
	if (!PyArg_ParseTuple(args, "KsO", &id, &field, &value))
		return nullptr;
	const std::string name = field;
	bool ok;
	if (name == "value")
	{
		const double number = PyFloat_AsDouble(value);
		if (PyErr_Occurred())
			return nullptr;
		ok = ScriptGui::SetValue(t_scriptId, id, static_cast<float>(number));
	}
	else if (name == "checked" || name == "visible")
	{
		const int truth = PyObject_IsTrue(value);
		if (truth < 0)
			return nullptr;
		ok = name == "checked" ? ScriptGui::SetChecked(t_scriptId, id, truth != 0) : ScriptGui::SetVisible(t_scriptId, id, truth != 0);
	}
	else if (name == "text")
	{
		Py_ssize_t length;
		const char* text = PyUnicode_AsUTF8AndSize(value, &length);
		if (!text)
			return nullptr;
		if (length > 65536)
			return GuiError("Widget text is limited to 65,536 bytes");
		ok = ScriptGui::SetText(t_scriptId, id, std::string(text, static_cast<size_t>(length)));
	}
	else
		return GuiError("Unknown widget field");
	if (!ok)
		return GuiError(name == "value" ? "Invalid value, or this widget no longer exists" : "");
	Py_RETURN_NONE;
}

PyObject* GuiSetRange(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long id;
	float min, max;
	if (!PyArg_ParseTuple(args, "Kff", &id, &min, &max))
		return nullptr;
	if (!ScriptGui::SetRange(t_scriptId, id, min, max))
		return GuiError("Slider range must be finite with min < max");
	Py_RETURN_NONE;
}

// Primitive tuples: (type, x0, y0, x1, y1, x2, y2, radius, thickness, rounding,
// color, text|None, size, font|None, bold), validated in the bootstrap first.
PyObject* GuiCanvasCommit(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	PyObject* list;
	if (!PyArg_ParseTuple(args, "KO", &window, &list))
		return nullptr;
	PyObject* items = PySequence_Fast(list, "Canvas primitives must be a sequence");
	if (!items)
		return nullptr;
	const Py_ssize_t count = PySequence_Fast_GET_SIZE(items);
	if (count < 0 || static_cast<size_t>(count) > ScriptGui::kMaxPrimitives)
	{
		Py_DECREF(items);
		return GuiError("A canvas commit is limited to 100,000 primitives");
	}
	std::vector<ScriptGui::Primitive> primitives;
	primitives.reserve(static_cast<size_t>(count));
	for (Py_ssize_t i = 0; i < count; ++i)
	{
		ScriptGui::Primitive primitive;
		int type;
		const char* text = nullptr;
		Py_ssize_t textLength = 0;
		const char* font = nullptr;
		int bold = 0;
		if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(items, i), "ifffffffffIz#fzp", &type,
				&primitive.p[0], &primitive.p[1], &primitive.p[2], &primitive.p[3], &primitive.p[4], &primitive.p[5],
				&primitive.radius, &primitive.thickness, &primitive.rounding, &primitive.color,
				&text, &textLength, &primitive.textSize, &font, &bold))
		{
			Py_DECREF(items);
			return nullptr;
		}
		if (type < 0 || type > static_cast<int>(ScriptGui::Primitive::Type::Text))
		{
			Py_DECREF(items);
			return GuiError("Unknown canvas primitive");
		}
		primitive.type = static_cast<ScriptGui::Primitive::Type>(type);
		if (text)
			primitive.text.assign(text, static_cast<size_t>(std::min<Py_ssize_t>(textLength, 4096)));
		if (font)
			primitive.font = font;
		primitive.bold = bold != 0;
		primitives.push_back(std::move(primitive));
	}
	Py_DECREF(items);
	if (!ScriptGui::CommitCanvas(t_scriptId, window, std::move(primitives)))
		return GuiError("This window has no canvas");
	Py_RETURN_NONE;
}

PyObject* GuiCanvasSize(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	if (!PyArg_ParseTuple(args, "K", &window))
		return nullptr;
	const auto size = ScriptGui::CanvasSize(t_scriptId, window);
	return size ? Py_BuildValue("(ii)", size->first, size->second) : GuiError("This window has no canvas");
}

PyObject* GuiCanvasInput(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	if (!PyArg_ParseTuple(args, "K", &window))
		return nullptr;
	const auto input = ScriptGui::GetCanvasInput(t_scriptId, window);
	if (!input)
		return GuiError("This window has no canvas");
	return Py_BuildValue("(ffNNNI)", double(input->mouseX), double(input->mouseY), PyBool_FromLong(input->inside),
		PyBool_FromLong(input->leftDown), PyBool_FromLong(input->rightDown), input->keyMask);
}

PyObject* GuiCanvasTakeClick(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	int right;
	if (!PyArg_ParseTuple(args, "Kp", &window, &right))
		return nullptr;
	const auto click = ScriptGui::TakeCanvasClick(t_scriptId, window, right != 0);
	if (!click)
		Py_RETURN_NONE;
	return Py_BuildValue("(ff)", double(click->first), double(click->second));
}

PyObject* GuiCanvasTakeWheel(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	if (!PyArg_ParseTuple(args, "K", &window))
		return nullptr;
	return PyFloat_FromDouble(ScriptGui::TakeCanvasWheel(t_scriptId, window));
}

// canvas.begin_edit(x, y, w, h, text) -> sequence number (0 if the canvas is gone)
PyObject* GuiCanvasEdit(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	float x, y, w, h;
	const char* text;
	if (!PyArg_ParseTuple(args, "Kffffs", &window, &x, &y, &w, &h, &text))
		return nullptr;
	return PyLong_FromUnsignedLongLong(ScriptGui::BeginCanvasEdit(t_scriptId, window, x, y, w, h, text));
}

PyObject* GuiCanvasEditCancel(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	if (!PyArg_ParseTuple(args, "K", &window))
		return nullptr;
	return PyBool_FromLong(ScriptGui::CancelCanvasEdit(t_scriptId, window));
}

// canvas.take_edit() -> None or (seq, committed, text)
PyObject* GuiCanvasTakeEdit(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned long long window;
	if (!PyArg_ParseTuple(args, "K", &window))
		return nullptr;
	const auto result = ScriptGui::TakeCanvasEdit(t_scriptId, window);
	if (!result)
		Py_RETURN_NONE;
	return Py_BuildValue("(KOs)", static_cast<unsigned long long>(result->seq), result->committed ? Py_True : Py_False,
		result->text.c_str());
}

PyObject* GuiOsd(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	const char* text;
	unsigned int duration;
	unsigned int color;
	if (!PyArg_ParseTuple(args, "sII", &text, &duration, &color))
		return nullptr;
	ScriptGui::AddOsdMessage(text, duration, color);
	Py_RETURN_NONE;
}

PyObject* GuiOsdClear(PyObject*, PyObject*)
{
	if (!RequireExecution())
		return nullptr;
	ScriptGui::ClearOsdMessages();
	Py_RETURN_NONE;
}

PyObject* GuiClipboard(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	const char* text;
	if (!PyArg_ParseTuple(args, "s", &text))
		return nullptr;
	ScriptGui::SetClipboard(text);
	Py_RETURN_NONE;
}

PyObject* GuiRemoveOwner(PyObject*, PyObject* value)
{
	const auto id = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	ScriptGui::RemoveOwner(id);
	Py_RETURN_NONE;
}

// overlay.mesh(group, positions, colors, lines, on_top, thickness, opacity, max_distance): positions are
// native-endian float32 x,y,z (array('f')); colors native-endian u32 ARGB, one per primitive or per vertex.
// max_distance: the group's draw distance (0 = the camera's).
PyObject* MeshSet(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int group, lines, onTop;
	float thickness = 0.0f, opacity = -1.0f, maxDistance = 0.0f;
	Py_buffer positions{}, colors{};
	if (!PyArg_ParseTuple(args, "iy*y*pp|fff", &group, &positions, &colors, &lines, &onTop, &thickness, &opacity,
			&maxDistance))
		return nullptr;
	auto release = [&] {
		PyBuffer_Release(&positions);
		PyBuffer_Release(&colors);
	};
	const size_t perPrimitive = lines ? 2 : 3;
	const size_t floats = static_cast<size_t>(positions.len) / sizeof(float);
	const size_t vertices = floats / 3;
	const size_t primitives = vertices / perPrimitive;
	const size_t colorCount = static_cast<size_t>(colors.len) / sizeof(uint32_t);
	const char* problem = nullptr;
	if (group < 0 || group >= static_cast<int>(kMeshGroups))
		problem = "Mesh group must be from 0 to 11";
	else if (positions.len % (sizeof(float) * 3 * perPrimitive) != 0)
		problem = "Mesh positions must hold whole primitives of float32 x,y,z vertices";
	else if (primitives > 2000000)
		problem = "A mesh group is limited to 2,000,000 primitives";
	else if (colors.len % sizeof(uint32_t) != 0 || (colorCount != primitives && colorCount != vertices && colorCount != 1))
		problem = "Mesh colors need one u32 per primitive, per vertex, or a single colour";
	else if (!std::isfinite(thickness) || thickness < 0.0f || thickness > 16.0f)
		problem = "Mesh line thickness must be from 0 (the camera's) to 16";
	else if (!std::isfinite(opacity) || opacity > 1.0f)
		problem = "Mesh opacity must be at most 1 (negative = the camera's)";
	else if (std::isnan(maxDistance))
		problem = "Mesh max_distance must be a number (0 = the camera's)";
	if (problem)
	{
		release();
		PyErr_SetString(PyExc_ValueError, problem);
		return nullptr;
	}
	auto mesh = std::make_shared<MeshGroup>();
	mesh->lines = lines != 0;
	mesh->onTop = onTop != 0;
	mesh->thickness = thickness;
	mesh->opacity = opacity < 0.0f ? -1.0f : opacity;
	mesh->maxDistance = std::max(0.0f, maxDistance);
	mesh->positions.resize(floats);
	std::memcpy(mesh->positions.data(), positions.buf, floats * sizeof(float));
	mesh->chunks = ChunkBounds(mesh->positions.data(), primitives, perPrimitive);
	const auto* source = static_cast<const uint32_t*>(colors.buf);
	mesh->colors.resize(primitives);
	for (size_t i = 0; i < primitives; ++i)
		mesh->colors[i] = colorCount == 1 ? source[0] : colorCount == primitives ? source[i] : source[i * perPrimitive];
	release();
	UpdateMesh(t_scriptId, [&](MeshScene& scene) {
		scene.groups[group] = primitives ? std::move(mesh) : nullptr;
	});
	Py_RETURN_NONE;
}

// overlay.mesh_set_distance(group, max_distance): change a group's draw distance without re-uploading geometry.
PyObject* MeshSetDistance(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	int group;
	float maxDistance = 0.0f;
	if (!PyArg_ParseTuple(args, "if", &group, &maxDistance))
		return nullptr;
	if (group < 0 || group >= static_cast<int>(kMeshGroups))
	{
		PyErr_SetString(PyExc_ValueError, "Mesh group must be from 0 to 15");
		return nullptr;
	}
	if (std::isnan(maxDistance))
	{
		PyErr_SetString(PyExc_ValueError, "Mesh max_distance must be a number (0 = the camera's)");
		return nullptr;
	}
	maxDistance = std::max(0.0f, maxDistance);
	UpdateMesh(t_scriptId, [&](MeshScene& scene) {
		if (!scene.groups[group])
			return;
		// groups hold shared_ptr<const MeshGroup>; copy before mutating maxDistance.
		auto mesh = std::make_shared<MeshGroup>(*scene.groups[group]);
		mesh->maxDistance = maxDistance;
		scene.groups[group] = std::move(mesh);
	});
	Py_RETURN_NONE;
}

bool FloatSequence(PyObject* value, float* output, size_t count, const char* message)
{
	PyObject* items = PySequence_Fast(value, message);
	if (!items)
		return false;
	bool ok = static_cast<size_t>(PySequence_Fast_GET_SIZE(items)) == count;
	for (size_t i = 0; ok && i < count; ++i)
	{
		const double number = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(items, static_cast<Py_ssize_t>(i)));
		ok = !PyErr_Occurred() && std::isfinite(number);
		output[i] = static_cast<float>(number);
	}
	Py_DECREF(items);
	if (!ok)
	{
		PyErr_Clear();
		PyErr_SetString(PyExc_ValueError, message);
	}
	return ok;
}

// overlay.mesh_camera(view12, proj16, ...): per-frame camera and display settings.
PyObject* MeshCamera(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* view;
	PyObject* proj;
	MeshState state;
	int flip, enabled;
	unsigned int maxTriangles, background = 0;
	int occlude = 0;
	if (!PyArg_ParseTuple(args, "OOpffffIp|Ipf", &view, &proj, &flip, &state.fillOpacity, &state.lineOpacity,
			&state.maxDistance, &state.lineThickness, &maxTriangles, &enabled, &background, &occlude,
			&state.occluderDistance) ||
		!FloatSequence(view, state.view, 12, "The view matrix needs 12 finite numbers") ||
		!FloatSequence(proj, state.proj, 16, "The projection matrix needs 16 finite numbers"))
		return nullptr;
	state.flipY = flip != 0;
	state.background = background;
	state.occlude = occlude != 0;
	state.enabled = enabled != 0;
	state.fillOpacity = std::clamp(state.fillOpacity, 0.0f, 1.0f);
	state.lineOpacity = std::clamp(state.lineOpacity, 0.0f, 1.0f);
	state.maxDistance = std::max(0.0f, state.maxDistance);
	state.occluderDistance = std::isfinite(state.occluderDistance) ? std::max(0.0f, state.occluderDistance) : 0.0f;
	state.lineThickness = std::clamp(state.lineThickness, 0.5f, 16.0f);
	state.maxTriangles = std::min(maxTriangles, 200000u);
	UpdateMesh(t_scriptId, [&](MeshScene& scene) {
		scene.state = state;
	});
	Py_RETURN_NONE;
}

// overlay.mesh_occluder(positions): triangles (float32 x,y,z) that hide what is behind them when the
// camera's occlude flag is set; they are never drawn. An empty array removes the occluder.
PyObject* MeshOccluder(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	Py_buffer positions{};
	if (!PyArg_ParseTuple(args, "y*", &positions))
		return nullptr;
	const size_t floats = static_cast<size_t>(positions.len) / sizeof(float);
	if (positions.len % (sizeof(float) * 9) != 0 || floats / 9 > 2000000)
	{
		PyBuffer_Release(&positions);
		PyErr_SetString(PyExc_ValueError, "Occluder positions must be whole float32 x,y,z triangles (at most 2,000,000)");
		return nullptr;
	}
	auto occluder = std::make_shared<OccluderMesh>();
	occluder->positions.resize(floats);
	std::memcpy(occluder->positions.data(), positions.buf, floats * sizeof(float));
	PyBuffer_Release(&positions);
	occluder->chunks = ChunkBounds(occluder->positions.data(), floats / 9, 3);
	UpdateMesh(t_scriptId, [&](MeshScene& scene) {
		scene.occluder = occluder->positions.empty() ? nullptr : std::move(occluder);
	});
	Py_RETURN_NONE;
}

PyObject* MeshClear(PyObject*, PyObject*)
{
	if (!RequireExecution())
		return nullptr;
	ClearMesh(t_scriptId);
	Py_RETURN_NONE;
}

PyObject* MeshRemoveOwner(PyObject*, PyObject* value)
{
	const auto id = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	if (id)
		ClearMesh(id);
	Py_RETURN_NONE;
}

bool HookArmedLocked(uint32_t address)
{
	return std::any_of(s_hooks.begin(), s_hooks.end(), [&](const CodeHook& hook) { return hook.address == address; });
}

// Removes hooks matching pred; disarms addresses that no longer have a hook.
template<typename Pred>
void RemoveHooksWhere(Pred pred)
{
	std::vector<uint32_t> disarm;
	{
		std::lock_guard lock(s_hookMutex);
		std::vector<uint32_t> addresses;
		for (const auto& hook : s_hooks)
			if (pred(hook))
			{
				addresses.push_back(hook.address);
				if (GuestMemory::IsTitleActive())
					for (const auto& [object, patch] : hook.patches)
						RevertPatch(object, patch);    // a stopped script's offsets come back out
			}
		s_hooks.erase(std::remove_if(s_hooks.begin(), s_hooks.end(), pred), s_hooks.end());
		for (uint32_t address : addresses)
			if (!HookArmedLocked(address) && std::find(disarm.begin(), disarm.end(), address) == disarm.end())
				disarm.push_back(address);
	}
	if (s_hookBackend.remove && !disarm.empty())
	{
		Untimed untimed;                                       // as InstallHookUntimed: Cemu's time, not the script's
		for (uint32_t address : disarm)
			s_hookBackend.remove(address);
	}
}

// memory._hook_add(address, [(addr, size), ...], expected_opcode or -1) -> hook id
PyObject* HookAdd(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* addressValue;
	PyObject* rangesValue;
	long long expected;
	uint32_t address;
	if (!PyArg_ParseTuple(args, "OOL", &addressValue, &rangesValue, &expected) || !Address(addressValue, address))
		return nullptr;
	if (address & 3)
	{
		PyErr_SetString(PyExc_ValueError, "A code hook address must be 4-byte aligned");
		return nullptr;
	}
	PyObject* items = PySequence_Fast(rangesValue, "ranges must be a sequence of (address, size) pairs");
	if (!items)
		return nullptr;
	CodeHook hook;
	size_t total = 0;
	for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(items); ++i)
	{
		unsigned int rangeAddress, rangeSize;
		if (!PyArg_ParseTuple(PySequence_Fast_GET_ITEM(items, i), "II", &rangeAddress, &rangeSize))
		{
			Py_DECREF(items);
			return nullptr;
		}
		total += rangeSize;
		hook.ranges.emplace_back(rangeAddress, rangeSize);
	}
	Py_DECREF(items);
	if (hook.ranges.empty() || total == 0 || total > kMaxHookBytes)
	{
		PyErr_SetString(PyExc_ValueError, "A code hook needs 1 byte to 1 MiB of ranges");
		return nullptr;
	}
	if (!s_hookBackend.install || !s_hookBackend.remove)
	{
		PyErr_SetString(PyExc_RuntimeError, "Code hooks are not available in this build");
		return nullptr;
	}
	hook.data.assign(total, 0);
	hook.address = address;
	hook.owner = t_scriptId;
	bool needInstall;
	{
		std::lock_guard lock(s_hookMutex);
		if (s_hooks.size() >= kMaxHooks)
		{
			PyErr_SetString(PyExc_RuntimeError, "Too many code hooks");
			return nullptr;
		}
		needInstall = !HookArmedLocked(address);
	}
	if (needInstall)
	{
		std::string error;
		if (!InstallHookUntimed(address, expected, error))
		{
			PyErr_SetString(PyExc_ValueError, error.c_str());
			return nullptr;
		}
	}
	std::lock_guard lock(s_hookMutex);
	hook.id = s_nextHookId++;
	s_hooks.push_back(std::move(hook));
	return PyLong_FromUnsignedLongLong(s_hooks.back().id);
}

// memory._hook_read(id) -> (hits, frame, bytes or None)
PyObject* HookRead(PyObject*, PyObject* args)
{
	unsigned long long id;
	if (!PyArg_ParseTuple(args, "K", &id))
		return nullptr;
	std::lock_guard lock(s_hookMutex);
	for (const auto& hook : s_hooks)
	{
		if (hook.id != id)
			continue;
		if (!hook.valid)
			return Py_BuildValue("KKO", static_cast<unsigned long long>(hook.hits),
				static_cast<unsigned long long>(hook.frame), Py_None);
		return Py_BuildValue("KKy#", static_cast<unsigned long long>(hook.hits),
			static_cast<unsigned long long>(hook.frame), hook.data.data(), static_cast<Py_ssize_t>(hook.data.size()));
	}
	PyErr_SetString(PyExc_KeyError, "Unknown code hook");
	return nullptr;
}

// memory._patch_hook_add(address, register, expected_opcode or -1) -> hook id
PyObject* PatchHookAdd(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	PyObject* addressValue;
	int reg;
	long long expected;
	uint32_t address;
	if (!PyArg_ParseTuple(args, "OiL", &addressValue, &reg, &expected) || !Address(addressValue, address))
		return nullptr;
	if (address & 3 || reg < 0 || reg > 31)
	{
		PyErr_SetString(PyExc_ValueError, "A patch hook needs a 4-byte aligned address and a register 0-31");
		return nullptr;
	}
	if (!s_hookBackend.install || !s_hookBackend.remove)
	{
		PyErr_SetString(PyExc_RuntimeError, "Code hooks are not available in this build");
		return nullptr;
	}
	bool needInstall;
	{
		std::lock_guard lock(s_hookMutex);
		if (s_hooks.size() >= kMaxHooks)
		{
			PyErr_SetString(PyExc_RuntimeError, "Too many code hooks");
			return nullptr;
		}
		needInstall = !HookArmedLocked(address);
	}
	if (needInstall)
	{
		std::string error;
		if (!InstallHookUntimed(address, expected, error))
		{
			PyErr_SetString(PyExc_ValueError, error.c_str());
			return nullptr;
		}
	}
	CodeHook hook;
	hook.address = address;
	hook.owner = t_scriptId;
	hook.reg = reg;
	std::lock_guard lock(s_hookMutex);
	hook.id = s_nextHookId++;
	s_hooks.push_back(std::move(hook));
	return PyLong_FromUnsignedLongLong(s_hooks.back().id);
}

// memory._patch_hook_set(id, object, [(offset, delta), ...] or None): None takes the patch out.
PyObject* PatchHookSet(PyObject*, PyObject* args)
{
	unsigned long long id;
	unsigned int object;
	PyObject* addsValue;
	int absolute = 0;
	if (!PyArg_ParseTuple(args, "KIO|p", &id, &object, &addsValue, &absolute))
		return nullptr;
	std::vector<std::pair<uint32_t, float>> adds;
	std::vector<std::pair<uint32_t, uint16_t>> halves;
	if (addsValue != Py_None)
	{
		PyObject* items = PySequence_Fast(addsValue, "patches must be a sequence of (offset, delta) pairs");
		if (!items)
			return nullptr;
		for (Py_ssize_t i = 0; i < PySequence_Fast_GET_SIZE(items); ++i)
		{
			PyObject* item = PySequence_Fast_GET_ITEM(items, i);
			if (PyTuple_Check(item) && PyTuple_GET_SIZE(item) == 3)
			{
				// (offset, value, 2): an absolute 16-bit write, e.g. an s16 angle
				unsigned int offset, value;
				int size;
				if (!PyArg_ParseTuple(item, "IIi", &offset, &value, &size) || size != 2 || !absolute ||
					(offset & 1) || value > 0xFFFF)
				{
					Py_DECREF(items);
					if (!PyErr_Occurred())
						PyErr_SetString(PyExc_ValueError,
							"16-bit patches are (offset, value 0-0xFFFF, 2), 2-byte aligned and absolute only");
					return nullptr;
				}
				halves.emplace_back(offset, static_cast<uint16_t>(value));
				continue;
			}
			unsigned int offset;
			float delta;
			// Absolute patches may reach any address: the offset wraps around the 32-bit address space,
			// so a hook keyed on a fixed object can also write to another one (e.g. a global).
			if (!PyArg_ParseTuple(item, "If", &offset, &delta) || !std::isfinite(delta) ||
				(!absolute && offset > 0x10000) || (offset & 3))
			{
				Py_DECREF(items);
				if (!PyErr_Occurred())
					PyErr_SetString(PyExc_ValueError,
						"Patch offsets are 4-byte aligned with finite values (relative patches: up to 0x10000)");
				return nullptr;
			}
			adds.emplace_back(offset, delta);
		}
		Py_DECREF(items);
	}
	std::lock_guard lock(s_hookMutex);
	for (auto& hook : s_hooks)
	{
		if (hook.id != id || hook.reg < 0)
			continue;
		const auto it = hook.patches.find(object);
		if (it != hook.patches.end())
		{
			RevertPatch(object, it->second); // a new delta starts from the game's own values
			hook.patches.erase(it);
		}
		if (addsValue != Py_None && (!adds.empty() || !halves.empty()))
		{
			auto& patch = hook.patches[object];
			patch.adds = std::move(adds);
			patch.halves = std::move(halves);
			patch.absolute = absolute != 0;
		}
		Py_RETURN_NONE;
	}
	PyErr_SetString(PyExc_KeyError, "Unknown patch hook");
	return nullptr;
}

// overlay._capture_mouse(flag): while captured, main-window clicks are not GamePad touches.
PyObject* OverlayCaptureMouse(PyObject*, PyObject* value)
{
	if (!RequireExecution())
		return nullptr;
	const int flag = PyObject_IsTrue(value);
	if (flag < 0)
		return nullptr;
	if (flag)
		s_pointerOwner.store(t_scriptId);
	else
		ReleasePointer(t_scriptId);
	Py_RETURN_NONE;
}

// overlay._mouse() -> (x, y, inside, left, right) in overlay canvas coordinates
PyObject* OverlayMouse(PyObject*, PyObject*)
{
	const PointerState pointer = GetPointer();
	return Py_BuildValue("ffNNN", pointer.x, pointer.y, PyBool_FromLong(pointer.inside), PyBool_FromLong(pointer.left),
		PyBool_FromLong(pointer.right));
}

PyObject* HookRemove(PyObject*, PyObject* args)
{
	unsigned long long id;
	if (!PyArg_ParseTuple(args, "K", &id))
		return nullptr;
	RemoveHooksWhere([&](const CodeHook& hook) { return hook.id == id; });
	Py_RETURN_NONE;
}

// ---- guest function calls (see GuestCallBackend) ----
GuestCallBackend s_callBackend;
GameFileBackend s_fileBackend;

// cemu.files.read(path) -> bytes, or None when there is no such file (or no title running). No RequireExecution: the
// file system is thread-safe, so a script's background thread may read too; the GIL is let go while reading.
PyObject* GameFileRead(PyObject*, PyObject* args)
{
	const char* path;
	if (!PyArg_ParseTuple(args, "s", &path))
		return nullptr;
	if (!s_fileBackend.read)
	{
		PyErr_SetString(PyExc_RuntimeError, "Game files are not available in this build");
		return nullptr;
	}
	const std::string name(path);
	std::vector<uint8_t> data;
	bool ok;
	Py_BEGIN_ALLOW_THREADS
	ok = s_fileBackend.read(name, data);
	Py_END_ALLOW_THREADS
	if (!ok)
		Py_RETURN_NONE;
	return PyBytes_FromStringAndSize(reinterpret_cast<const char*>(data.data()), static_cast<Py_ssize_t>(data.size()));
}

// cemu.files.listdir(path) -> [(name, is a folder)], or None when there is no such folder.
PyObject* GameFileList(PyObject*, PyObject* args)
{
	const char* path;
	if (!PyArg_ParseTuple(args, "s", &path))
		return nullptr;
	if (!s_fileBackend.list)
	{
		PyErr_SetString(PyExc_RuntimeError, "Game files are not available in this build");
		return nullptr;
	}
	const std::string name(path);
	std::vector<std::pair<std::string, bool>> entries;
	bool ok;
	Py_BEGIN_ALLOW_THREADS
	ok = s_fileBackend.list(name, entries);
	Py_END_ALLOW_THREADS
	if (!ok)
		Py_RETURN_NONE;
	PyObject* list = PyList_New(static_cast<Py_ssize_t>(entries.size()));
	if (!list)
		return nullptr;
	for (size_t i = 0; i < entries.size(); ++i)
	{
		PyObject* item = Py_BuildValue("(s#O)", entries[i].first.data(), static_cast<Py_ssize_t>(entries[i].first.size()),
			entries[i].second ? Py_True : Py_False);
		if (!item)
		{
			Py_DECREF(list);
			return nullptr;
		}
		PyList_SET_ITEM(list, static_cast<Py_ssize_t>(i), item);
	}
	return list;
}
struct GuestCall
{
	uint64_t id = 0, owner = 0;
	uint32_t address = 0;
	std::vector<uint32_t> gpr;
	std::vector<double> fpr;
};
struct GuestCallResult
{
	uint64_t owner = 0;
	bool done = false, ok = false;
	uint32_t r3 = 0;
	double f1 = 0.0;
	std::string error;
};
std::mutex s_callMutex;
std::deque<GuestCall> s_pendingCalls;
std::unordered_map<uint64_t, GuestCallResult> s_callResults;
std::map<uint64_t, std::vector<std::pair<uint32_t, uint32_t>>> s_scratch; // owner -> (address, size)
uint64_t s_nextCallId = 1;

// owner 0: every script's calls and scratch memory.
void ClearGuestCalls(uint64_t owner)
{
	std::vector<uint32_t> release;
	{
		std::lock_guard lock(s_callMutex);
		std::erase_if(s_pendingCalls, [&](const GuestCall& call) { return !owner || call.owner == owner; });
		std::erase_if(s_callResults, [&](const auto& entry) { return !owner || entry.second.owner == owner; });
		for (auto it = s_scratch.begin(); it != s_scratch.end();)
		{
			if (owner && it->first != owner)
			{
				++it;
				continue;
			}
			for (const auto& block : it->second)
				release.push_back(block.first);
			it = s_scratch.erase(it);
		}
	}
	for (const uint32_t address : release)
	{
		GuestMemory::DisallowRange(address);
		if (s_callBackend.release && GuestMemory::IsTitleActive())
			s_callBackend.release(address);
	}
}

// memory._call_queue(address, (r3, r4, ...), (f1, f2, ...), expected_opcode or -1) -> call id
PyObject* CallQueue(PyObject*, PyObject* args)
{
	if (!RequireExecution())
		return nullptr;
	unsigned int address;
	PyObject* gprs;
	PyObject* fprs;
	long long expected;
	if (!PyArg_ParseTuple(args, "IOOL", &address, &gprs, &fprs, &expected))
		return nullptr;
	if (!s_callBackend.call || !s_callBackend.opcode)
	{
		PyErr_SetString(PyExc_RuntimeError, "Guest function calls are not available in this build");
		return nullptr;
	}
	if ((address & 3) || address < 0x02000000u || address >= 0x10000000u)
	{
		PyErr_Format(PyExc_ValueError, "0x%08X is not a game code address", address);
		return nullptr;
	}
	const int64_t opcode = s_callBackend.opcode(address);
	if (opcode < 0 || (expected >= 0 && opcode != expected))
	{
		PyErr_Format(PyExc_ValueError, "The instruction at 0x%08X is not the expected one; is this the right game "
			"executable?", address);
		return nullptr;
	}
	GuestCall call;
	call.address = address;
	PyObject* gprList = PySequence_Fast(gprs, "Integer arguments must be a sequence");
	if (!gprList)
		return nullptr;
	const Py_ssize_t gprCount = PySequence_Fast_GET_SIZE(gprList);
	for (Py_ssize_t i = 0; i < gprCount && i < 9; ++i)
	{
		const unsigned long long value = PyLong_AsUnsignedLongLongMask(PySequence_Fast_GET_ITEM(gprList, i));
		if (PyErr_Occurred())
		{
			Py_DECREF(gprList);
			return nullptr;
		}
		call.gpr.push_back(static_cast<uint32_t>(value));
	}
	Py_DECREF(gprList);
	PyObject* fprList = PySequence_Fast(fprs, "Float arguments must be a sequence");
	if (!fprList)
		return nullptr;
	const Py_ssize_t fprCount = PySequence_Fast_GET_SIZE(fprList);
	for (Py_ssize_t i = 0; i < fprCount && i < 9; ++i)
	{
		const double value = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(fprList, i));
		if (PyErr_Occurred() || !std::isfinite(value))
		{
			Py_DECREF(fprList);
			if (!PyErr_Occurred())
				PyErr_SetString(PyExc_ValueError, "Float arguments must be finite");
			return nullptr;
		}
		call.fpr.push_back(value);
	}
	Py_DECREF(fprList);
	if (call.gpr.size() > 8 || call.fpr.size() > 8)
	{
		PyErr_SetString(PyExc_ValueError, "At most 8 integer and 8 float arguments");
		return nullptr;
	}
	std::lock_guard lock(s_callMutex);
	size_t pending = 0;
	for (const auto& queued : s_pendingCalls)
		pending += queued.owner == t_scriptId;
	if (pending >= kMaxPendingCalls)
	{
		PyErr_Format(PyExc_RuntimeError, "At most %zu guest calls can wait at once", kMaxPendingCalls);
		return nullptr;
	}
	call.id = s_nextCallId++;
	call.owner = t_scriptId;
	s_callResults[call.id] = GuestCallResult{t_scriptId};
	s_pendingCalls.push_back(std::move(call));
	return PyLong_FromUnsignedLongLong(s_nextCallId - 1);
}

// memory._call_result(id) -> None while waiting, else (r3, f1); raises for a failed call. Read once.
PyObject* CallResult(PyObject*, PyObject* value)
{
	if (!RequireExecution())
		return nullptr;
	const auto id = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	GuestCallResult result;
	{
		std::lock_guard lock(s_callMutex);
		const auto it = s_callResults.find(id);
		if (it == s_callResults.end() || it->second.owner != t_scriptId)
		{
			PyErr_SetString(PyExc_ValueError, "Unknown guest call (results are read once)");
			return nullptr;
		}
		if (!it->second.done)
			Py_RETURN_NONE;
		result = std::move(it->second);
		s_callResults.erase(it);
	}
	if (!result.ok)
	{
		PyErr_SetString(PyExc_RuntimeError, result.error.c_str());
		return nullptr;
	}
	return Py_BuildValue("(kd)", static_cast<unsigned long>(result.r3), result.f1);
}

// memory._scratch_alloc(size) -> guest address of zeroed memory, released when the script stops.
PyObject* ScratchAlloc(PyObject*, PyObject* value)
{
	if (!RequireExecution())
		return nullptr;
	const long size = PyLong_AsLong(value);
	if (PyErr_Occurred())
		return nullptr;
	if (!s_callBackend.allocate || !s_callBackend.release)
	{
		PyErr_SetString(PyExc_RuntimeError, "Guest memory allocation is not available in this build");
		return nullptr;
	}
	uint32_t used = 0;
	{
		std::lock_guard lock(s_callMutex);
		for (const auto& block : s_scratch[t_scriptId])
			used += block.second;
	}
	if (size < 1 || static_cast<uint32_t>(size) > kMaxScratchBytes - used)
	{
		PyErr_Format(PyExc_ValueError, "Scratch blocks are 1 byte to %u bytes in all per script", kMaxScratchBytes);
		return nullptr;
	}
	const uint32_t address = s_callBackend.allocate(static_cast<uint32_t>(size));
	if (!address)
	{
		PyErr_SetString(PyExc_MemoryError, "The game's system heap has no room for the scratch block");
		return nullptr;
	}
	GuestMemory::AllowRange(address, static_cast<uint32_t>(size));
	std::vector<uint8_t> zero(static_cast<size_t>(size));
	std::string error;
	if (!GuestMemory::Write(address, zero.data(), zero.size(), error))
	{
		GuestMemory::DisallowRange(address);
		s_callBackend.release(address);
		PyErr_SetString(PyExc_RuntimeError, error.c_str());
		return nullptr;
	}
	std::lock_guard lock(s_callMutex);
	s_scratch[t_scriptId].emplace_back(address, static_cast<uint32_t>(size));
	return PyLong_FromUnsignedLong(address);
}

PyObject* CallRemoveOwner(PyObject*, PyObject* value)
{
	const auto owner = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	if (owner)
		ClearGuestCalls(owner);
	Py_RETURN_NONE;
}

// Runs the queue; called by OnFrame with no scripting lock and without the GIL.
void RunGuestCalls()
{
	for (;;)
	{
		GuestCall call;
		{
			std::lock_guard lock(s_callMutex);
			if (s_pendingCalls.empty())
				return;
			call = std::move(s_pendingCalls.front());
			s_pendingCalls.pop_front();
		}
		GuestCallResult result{call.owner};
		result.done = true;
		if (!GuestMemory::IsTitleActive())
			result.error = "The game is not running";
		else
			result.ok = s_callBackend.call(call.address, call.gpr.data(), call.gpr.size(), call.fpr.data(),
				call.fpr.size(), result.r3, result.f1, result.error);
		std::lock_guard lock(s_callMutex);
		const auto it = s_callResults.find(call.id);
		if (it != s_callResults.end())      // gone when the script stopped meanwhile
			it->second = std::move(result);
	}
}

PyObject* HookRemoveOwner(PyObject*, PyObject* value)
{
	const auto owner = PyLong_AsUnsignedLongLong(value);
	if (PyErr_Occurred())
		return nullptr;
	if (owner)
		RemoveHooksWhere([&](const CodeHook& hook) { return hook.owner == owner; });
	Py_RETURN_NONE;
}

PyMethodDef s_methods[] = {
	{"_call_queue", CallQueue, METH_VARARGS, nullptr},
	{"_call_result", CallResult, METH_O, nullptr},
	{"_scratch_alloc", ScratchAlloc, METH_O, nullptr},
	{"_call_remove_owner", CallRemoveOwner, METH_O, nullptr},
	{"_hook_add", HookAdd, METH_VARARGS, nullptr},
	{"_hook_read", HookRead, METH_VARARGS, nullptr},
	{"_hook_remove", HookRemove, METH_VARARGS, nullptr},
	{"_patch_hook_add", PatchHookAdd, METH_VARARGS, nullptr},
	{"_patch_hook_set", PatchHookSet, METH_VARARGS, nullptr},
	{"_overlay_mouse", OverlayMouse, METH_NOARGS, nullptr},
	{"_overlay_capture_mouse", OverlayCaptureMouse, METH_O, nullptr},
	{"_hook_remove_owner", HookRemoveOwner, METH_O, nullptr},
	{"mesh_set", MeshSet, METH_VARARGS, nullptr},
	{"mesh_set_distance", MeshSetDistance, METH_VARARGS, nullptr},
	{"mesh_camera", MeshCamera, METH_VARARGS, nullptr},
	{"mesh_clear", MeshClear, METH_NOARGS, nullptr},
	{"mesh_stats", MeshStats, METH_NOARGS, nullptr},
	{"mesh_occluder", MeshOccluder, METH_VARARGS, nullptr},
	{"_mesh_remove_owner", MeshRemoveOwner, METH_O, nullptr},
	{"gui_window", GuiWindow, METH_VARARGS, nullptr},
	{"gui_enable_canvas", GuiEnableCanvas, METH_VARARGS, nullptr},
	{"gui_add", GuiAdd, METH_VARARGS, nullptr},
	{"gui_take_clicked", GuiTakeClicked, METH_VARARGS, nullptr},
	{"gui_get", GuiGet, METH_VARARGS, nullptr},
	{"gui_set", GuiSet, METH_VARARGS, nullptr},
	{"gui_set_range", GuiSetRange, METH_VARARGS, nullptr},
	{"gui_canvas_commit", GuiCanvasCommit, METH_VARARGS, nullptr},
	{"gui_canvas_size", GuiCanvasSize, METH_VARARGS, nullptr},
	{"gui_canvas_input", GuiCanvasInput, METH_VARARGS, nullptr},
	{"gui_canvas_take_click", GuiCanvasTakeClick, METH_VARARGS, nullptr},
	{"gui_canvas_take_wheel", GuiCanvasTakeWheel, METH_VARARGS, nullptr},
	{"gui_canvas_edit", GuiCanvasEdit, METH_VARARGS, nullptr},
	{"gui_canvas_edit_cancel", GuiCanvasEditCancel, METH_VARARGS, nullptr},
	{"gui_canvas_take_edit", GuiCanvasTakeEdit, METH_VARARGS, nullptr},
	{"gui_osd", GuiOsd, METH_VARARGS, nullptr},
	{"gui_osd_clear", GuiOsdClear, METH_NOARGS, nullptr},
	{"gui_clipboard", GuiClipboard, METH_VARARGS, nullptr},
	{"_gui_remove_owner", GuiRemoveOwner, METH_O, nullptr},
	{"_begin_execution", BeginExecution, METH_VARARGS, nullptr},
	{"_end_execution", EndExecution, METH_NOARGS, nullptr},
	{"_set_status", SetStatus, METH_VARARGS, nullptr},
	{"_log", NativeLog, METH_O, nullptr},
	{"_clear_script_controller", ClearScriptController, METH_O, nullptr},
	{"_overlay_publish", OverlayPublish, METH_O, nullptr},
	{"_overlay_image_load", OverlayImageLoad, METH_VARARGS, nullptr},
	{"_overlay_image_free", OverlayImageFree, METH_O, nullptr},
	{"_overlay_images_remove_owner", OverlayImagesRemoveOwner, METH_O, nullptr},
	{"read_bytes", ReadBytes, METH_VARARGS, "Read bytes at a Wii U virtual address."},
	{"read_many", ReadMany, METH_VARARGS, nullptr},
	{"read_u32_many", ReadU32Many, METH_O, nullptr},
	{"fast_shape_geometry", FastShapeGeometry, METH_VARARGS, nullptr},
	{"fast_tris_new", FastTrisNew, METH_VARARGS, nullptr},
	{"fast_tris_set", FastTrisSet, METH_VARARGS, nullptr},
	{"fast_tris_drop", FastTrisDrop, METH_VARARGS, nullptr},
	{"fast_tris_count", FastTrisCount, METH_VARARGS, nullptr},
	{"fast_tris_hits", FastTrisHits, METH_VARARGS, nullptr},
	{"fast_mesh_triangles", FastMeshTriangles, METH_VARARGS, nullptr},
	{"fast_botw_actors", FastBotwActors, METH_VARARGS, nullptr},
	{"fast_havok_shape", FastHavokShape, METH_VARARGS, nullptr},
	{"write_bytes", WriteBytes, METH_VARARGS, "Write data bytes at a Wii U virtual address."},
	{"is_valid_address", ValidAddress, METH_VARARGS, nullptr},
	{"get_regions", GetRegions, METH_NOARGS, nullptr},
	{"get_game_info", GetGameInfo, METH_NOARGS, nullptr},
	{"game_file_read", GameFileRead, METH_VARARGS, nullptr},
	{"game_file_list", GameFileList, METH_VARARGS, nullptr},
	{"get_frame_count", FrameCount, METH_NOARGS, nullptr},
	{"get_controller_state", GetController, METH_VARARGS, nullptr},
	{"get_physical_controller_state", GetPhysicalController, METH_VARARGS, nullptr},
	{"get_pro_controller_state", GetProController, METH_VARARGS, nullptr},
	{"block_pro_controller", BlockProController, METH_O, nullptr},
	{"set_controller_state", SetController, METH_VARARGS, nullptr},
	{"clear_controller_state", ClearControllerState, METH_VARARGS, nullptr},
	{nullptr, nullptr, 0, nullptr},
};

PyModuleDef s_nativeModule = {PyModuleDef_HEAD_INIT, "_cemu_native", nullptr, -1, s_methods};

PyObject* InitNative()
{
	PyObject* module = PyModule_Create(&s_nativeModule);
	if (!module)
		return nullptr;
	s_cancelledException = PyErr_NewException("_cemu_native.Cancelled", PyExc_BaseException, nullptr);
	if (!s_cancelledException || PyModule_AddObjectRef(module, "Cancelled", s_cancelledException) != 0)
	{
		Py_DECREF(module);
		return nullptr;
	}
	return module;
}

bool InitPython()
{
	if (s_pythonReady || s_pythonFailed)
		return s_pythonReady;
	if (PyImport_AppendInittab("_cemu_native", InitNative) == -1)
	{
		Log("Unable to register Cemu's Python API\n");
		s_pythonFailed = true;
		return false;
	}
	PyConfig config;
	PyConfig_InitIsolatedConfig(&config);
	config.install_signal_handlers = 0;
	config.parse_argv = 0;
#ifdef _WIN32
	// Wide strings: PyConfig_SetBytesString would decode the paths with the ANSI code page. A "python" folder next to
	// Cemu.exe holding a copy of the same Python install (Lib, DLLs) takes precedence over the build machine's install,
	// so a build can be moved to a PC without that install.
	std::filesystem::path home = _utf8ToPath(CEMU_PYTHON_HOME);
	std::filesystem::path program = _utf8ToPath(CEMU_PYTHON_EXECUTABLE);
	{
		std::wstring exe(MAX_PATH, L'\0');
		DWORD length;
		while ((length = GetModuleFileNameW(nullptr, exe.data(), static_cast<DWORD>(exe.size()))) == exe.size())
			exe.resize(exe.size() * 2);
		exe.resize(length);
		std::error_code error;
		const std::filesystem::path bundled = std::filesystem::path(exe).parent_path() / L"python";
		if (length && std::filesystem::is_regular_file(bundled / L"Lib" / L"os.py", error))
		{
			home = bundled;
			program = bundled / L"python.exe";
		}
	}
	Log("Python home: " + PathUtf8(home) + "\n");
	PyStatus status = PyConfig_SetString(&config, &config.home, home.c_str());
	if (!PyStatus_Exception(status))
		status = PyConfig_SetString(&config, &config.program_name, program.c_str());
#else
	std::string home = CEMU_PYTHON_HOME;
	std::string program = CEMU_PYTHON_EXECUTABLE;
#ifdef __APPLE__
	// The app's own copy of the Python it links (Contents/Resources/python, made by dist/macos/bundle_python.py)
	// takes precedence over the build machine's install, as the "python" folder does on Windows.
	{
		uint32_t size = 0;
		_NSGetExecutablePath(nullptr, &size);
		std::string exe(size, '\0');
		std::error_code error;
		if (size && _NSGetExecutablePath(exe.data(), &size) == 0)
		{
			exe.resize(std::strlen(exe.c_str()));
			const auto bundled = std::filesystem::path(exe).parent_path().parent_path() / "Resources" / "python";
			const std::string version = "python" + std::to_string(PY_MAJOR_VERSION) + "." + std::to_string(PY_MINOR_VERSION);
			if (std::filesystem::is_regular_file(bundled / "lib" / version / "os.py", error))
			{
				home = bundled.string();
				program = (bundled / "bin" / "python3").string();
			}
		}
	}
#endif
	Log("Python home: " + home + "\n");
	PyStatus status = PyConfig_SetBytesString(&config, &config.home, home.c_str());
	if (!PyStatus_Exception(status))
		status = PyConfig_SetBytesString(&config, &config.program_name, program.c_str());
#endif
	if (!PyStatus_Exception(status))
		status = Py_InitializeFromConfig(&config);
	if (PyStatus_Exception(status))
	{
		Log(std::string("Unable to initialize Python: ") + (status.err_msg ? status.err_msg : "unknown error") + "\n");
		PyConfig_Clear(&config);
		s_pythonFailed = true;
		return false;
	}
	PyConfig_Clear(&config);
	s_bootstrap = PyModule_New("_cemu_runtime");
	if (s_bootstrap)
	{
		PyObject* result = PyRun_String(kScriptingBootstrap, Py_file_input,
			PyModule_GetDict(s_bootstrap), PyModule_GetDict(s_bootstrap));
		if (result)
		{
			Py_DECREF(result);
			ApplyPackagePath();
			s_pythonReady = true;
		}
	}
	if (!s_pythonReady)
	{
		PyErr_Print();
		Log("Unable to initialize Cemu's Python scheduler\n");
		s_pythonFailed = true;
	}
	// Subsequent frame callbacks may come from another emulated CPU host thread.
	// Use PyGILState_Ensure for the one retained main interpreter, never transfer a
	// thread-owned PyThreadState between CPU threads.
	PyEval_SaveThread();
	return s_pythonReady;
}

void CallNoArgs(const char* name)
{
	PyObject* result = PyObject_CallMethod(s_bootstrap, name, nullptr);
	if (!result)
		PyErr_Print();
	Py_XDECREF(result);
}
#endif
}

bool IsAvailable()
{
#ifdef CEMU_HAS_PYTHON
	return true;
#else
	return false;
#endif
}

void Initialize(const std::filesystem::path& packagePath)
{
	std::lock_guard lock(s_runtimeMutex);
	s_packagePath = packagePath;
}

namespace
{
std::filesystem::path NormalizeScriptPath(const std::filesystem::path& path)
{
	std::error_code error;
	auto canonical = std::filesystem::weakly_canonical(path, error);
	if (error)
		canonical = std::filesystem::absolute(path, error);
	return (error ? path : canonical).lexically_normal();
}

bool IsTerminal(const std::string& state)
{
	return state == "finished" || state == "stopped" || state == "error";
}

// Caller holds s_stateMutex.
uint64_t QueueStartLocked(const std::filesystem::path& path);
void QueueStopLocked(uint64_t id);
}

uint64_t QueueStart(const std::filesystem::path& path)
{
	std::lock_guard lock(s_stateMutex);
	return QueueStartLocked(path);
}

namespace
{
uint64_t QueueStartLocked(const std::filesystem::path& path)
{
	// Toggling re-runs scripts; drop old finished records so the list stays bounded.
	if (s_scripts.size() >= 256)
	{
		for (auto it = s_scripts.begin(); it != s_scripts.end() && s_scripts.size() >= 192;)
		{
			const bool referenced = std::any_of(s_enabled.begin(), s_enabled.end(),
				[&](const auto& entry) { return entry.second == it->first; });
			it = IsTerminal(it->second.status.state) && !referenced ? s_scripts.erase(it) : std::next(it);
		}
	}
	const uint64_t id = s_nextId++;
	ScriptRecord record;
	record.status = {id, path, IsAvailable() ? "queued" : "error", IsAvailable() ? "" : "This build has no Python scripting support"};
	s_scripts.emplace(id, std::move(record));
	if (IsAvailable())
		s_commands.push_back({id, true});
	return id;
}

void QueueStopLocked(uint64_t id)
{
	if (auto it = s_scripts.find(id); it != s_scripts.end())
	{
		it->second.cancelled->store(true, std::memory_order_relaxed);
		s_commands.push_back({id, false});
		if (it->second.status.state == "queued" || it->second.status.state == "running")
			it->second.status.state = "stopping";
	}
}
}

void QueueStop(uint64_t id)
{
	std::lock_guard lock(s_stateMutex);
	QueueStopLocked(id);
}

void SetEnabled(const std::filesystem::path& path, bool enabled)
{
	const auto key = NormalizeScriptPath(path);
	std::lock_guard lock(s_stateMutex);
	const auto it = s_enabled.find(key);
	if (enabled && it == s_enabled.end())
		s_enabled.emplace(key, QueueStartLocked(key));
	else if (!enabled && it != s_enabled.end())
	{
		QueueStopLocked(it->second);
		s_enabled.erase(it);
	}
}

bool IsEnabled(const std::filesystem::path& path)
{
	const auto key = NormalizeScriptPath(path);
	std::lock_guard lock(s_stateMutex);
	return s_enabled.count(key) != 0;
}

void Restart(const std::filesystem::path& path)
{
	const auto key = NormalizeScriptPath(path);
	std::lock_guard lock(s_stateMutex);
	if (auto it = s_enabled.find(key); it != s_enabled.end())
		QueueStopLocked(it->second);
	s_enabled[key] = QueueStartLocked(key);
}

std::vector<std::pair<std::filesystem::path, uint64_t>> GetEnabled()
{
	std::lock_guard lock(s_stateMutex);
	return {s_enabled.begin(), s_enabled.end()};
}

void RequestStopAll()
{
	std::lock_guard lock(s_stateMutex);
	for (auto& [id, script] : s_scripts)
		script.cancelled->store(true, std::memory_order_relaxed);
	s_commands.clear();
}

void StopAll()
{
	RequestStopAll();
	std::lock_guard runtimeLock(s_runtimeMutex);
#ifdef CEMU_HAS_PYTHON
	if (s_pythonReady)
	{
		const auto gil = PyGILState_Ensure();
		CallNoArgs("_stop_all");
		PyGILState_Release(gil);
	}
#endif
	ClearController(0);
	ClearOverlay();
	ClearImages(0);
	ClearMesh(0);
	std::lock_guard lock(s_stateMutex);
	for (auto& [id, script] : s_scripts)
		if (script.status.state == "running" || script.status.state == "queued" || script.status.state == "stopping")
			script.status.state = "stopped";
}

void RunFrame();

void OnFrame()
{
	if (!GuestMemory::IsTitleActive())
		return;
	RunFrame();
	RunGuestCalls();      // after the scripts, with no scripting lock and without the GIL
}

void RunFrame()
{
	std::lock_guard runtimeLock(s_runtimeMutex);
	const uint64_t frame = ++s_frame;
#ifdef CEMU_HAS_PYTHON
	std::deque<Command> commands;
	{
		std::lock_guard lock(s_stateMutex);
		commands.swap(s_commands);
	}
	if (!s_pythonReady && commands.empty())
		return;
	if (!InitPython())
	{
		std::lock_guard lock(s_stateMutex);
		for (const auto& command : commands)
		{
			auto& status = s_scripts.at(command.id).status;
			status.state = "error";
			status.error = "Python initialization failed; see scripting output";
		}
		return;
	}
	const auto gil = PyGILState_Ensure();
	ApplyPackagePath();
	PyObject* result = PyObject_CallMethod(s_bootstrap, "_set_frame", "K", static_cast<unsigned long long>(frame));
	if (!result)
		PyErr_Print();
	Py_XDECREF(result);
	for (const auto& command : commands)
	{
		std::filesystem::path path;
		bool cancelled;
		{
			std::lock_guard lock(s_stateMutex);
			const auto& script = s_scripts.at(command.id);
			path = script.status.path;
			cancelled = script.cancelled->load(std::memory_order_relaxed);
		}
		if (command.start && !cancelled)
			result = PyObject_CallMethod(s_bootstrap, "_load", "Ks", static_cast<unsigned long long>(command.id), PathUtf8(path).c_str());
		else
		{
			result = PyObject_CallMethod(s_bootstrap, "_stop", "K", static_cast<unsigned long long>(command.id));
			std::lock_guard lock(s_stateMutex);
			if (s_scripts.at(command.id).status.state == "stopping")
				s_scripts.at(command.id).status.state = "stopped";
		}
		if (!result)
			PyErr_Print();
		Py_XDECREF(result);
	}
	result = PyObject_CallMethod(s_bootstrap, "_tick", "K", static_cast<unsigned long long>(frame));
	if (!result)
		PyErr_Print();
	Py_XDECREF(result);
	PyGILState_Release(gil);
#endif
}

void SetCodeHookBackend(const CodeHookBackend& backend)
{
	s_hookBackend = backend;
}

void SetGuestCallBackend(const GuestCallBackend& backend)
{
	s_callBackend = backend;
}

void SetGameFileBackend(const GameFileBackend& backend)
{
	s_fileBackend = backend;
}

namespace
{
bool ReadGuestFloat(uint32_t address, float& value)
{
	uint8_t bytes[4];
	std::string error;
	if (!GuestMemory::Read(address, bytes, 4, error))
		return false;
	const uint32_t bits = (uint32_t(bytes[0]) << 24) | (uint32_t(bytes[1]) << 16) | (uint32_t(bytes[2]) << 8) | bytes[3];
	std::memcpy(&value, &bits, 4);
	return true;
}

bool WriteGuestFloat(uint32_t address, float value)
{
	uint32_t bits;
	std::memcpy(&bits, &value, 4);
	const uint8_t bytes[4] = {uint8_t(bits >> 24), uint8_t(bits >> 16), uint8_t(bits >> 8), uint8_t(bits)};
	std::string error;
	return GuestMemory::Write(address, bytes, 4, error);
}

// Adds a patch's deltas to its object's fields, unless they still hold what it wrote last time
// (the game did not recompute them since), so offsets never compound.
void ApplyPatch(uint32_t object, FloatPatch& patch)
{
	if (patch.absolute)          // set the fields to the given values every time (e.g. a free camera)
	{
		for (const auto& [offset, value] : patch.adds)
			WriteGuestFloat(object + offset, value);
		for (const auto& [offset, value] : patch.halves)
		{
			const uint8_t bytes[2] = {uint8_t(value >> 8), uint8_t(value)};
			std::string error;
			GuestMemory::Write(object + offset, bytes, 2, error);
		}
		return;
	}
	std::vector<float> current(patch.adds.size());
	for (size_t i = 0; i < patch.adds.size(); ++i)
		if (!ReadGuestFloat(object + patch.adds[i].first, current[i]))
			return;
	if (patch.applied && current == patch.written)
		return;
	for (size_t i = 0; i < patch.adds.size(); ++i)
	{
		current[i] += patch.adds[i].second;
		if (!std::isfinite(current[i]) || !WriteGuestFloat(object + patch.adds[i].first, current[i]))
			return;
	}
	patch.written = std::move(current);
	patch.applied = true;
}

// Takes a patch back out when its fields still hold what it wrote (the object did not recompute them).
void RevertPatch(uint32_t object, const FloatPatch& patch)
{
	if (!patch.applied || patch.absolute)
		return;
	for (size_t i = 0; i < patch.adds.size(); ++i)
	{
		float value;
		if (!ReadGuestFloat(object + patch.adds[i].first, value) || value != patch.written[i])
			return;
	}
	for (size_t i = 0; i < patch.adds.size(); ++i)
		WriteGuestFloat(object + patch.adds[i].first, patch.written[i] - patch.adds[i].second);
}

std::mutex s_pointerMutex;
PointerState s_pointer;
}

bool IsPointerCaptured()
{
	return s_pointerOwner.load(std::memory_order_relaxed) != 0;
}

void ReleasePointer(uint64_t owner)
{
	uint64_t expected = owner;
	if (!owner)
		s_pointerOwner.store(0);
	else
		s_pointerOwner.compare_exchange_strong(expected, 0);
}

void SetMeshTiming(float projectMs, float drawMs, uint32_t primitives, bool reused)
{
	std::lock_guard lock(s_meshTimingMutex);
	s_meshProjectMs = projectMs;
	s_meshDrawMs = drawMs;
	s_meshPrimitives = primitives;
	s_meshFrames++;
	s_meshReused += reused ? 1 : 0;
}

void SetPointer(const PointerState& state)
{
	std::lock_guard lock(s_pointerMutex);
	s_pointer = state;
}

PointerState GetPointer()
{
	std::lock_guard lock(s_pointerMutex);
	return s_pointer;
}

void OnCodeHook(uint32_t address, const uint32_t* gpr)
{
	std::lock_guard lock(s_hookMutex);
	const uint64_t frame = s_frame.load(std::memory_order_relaxed);
	for (auto& hook : s_hooks)
	{
		if (hook.address != address)
			continue;
		if (hook.reg >= 0)
		{
			++hook.hits;
			hook.frame = frame;
			if (!gpr)
				continue;
			const auto it = hook.patches.find(gpr[hook.reg]);
			if (it != hook.patches.end())
				ApplyPatch(it->first, it->second);
			continue;
		}
		bool ok = true;
		size_t offset = 0;
		std::string error;
		for (const auto& [rangeAddress, rangeSize] : hook.ranges)
		{
			ok = ok && GuestMemory::Read(rangeAddress, hook.data.data() + offset, rangeSize, error);
			offset += rangeSize;
		}
		hook.valid = ok;
		hook.frame = frame;
		++hook.hits;
	}
}

void RemoveAllCodeHooks()
{
	RemoveHooksWhere([](const CodeHook&) { return true; });
}

void Shutdown()
{
	StopAll();
	// The scheduler has stopped and guest memory is still mapped: restore hooked instructions.
	RemoveAllCodeHooks();
	ClearGuestCalls(0);
	ScriptGui::Reset();
	ClearOverlay();
	s_frame.store(0, std::memory_order_relaxed);
	{
		std::lock_guard lock(s_padMutex);
		s_pads = {};
	}
	// Re-arm toggled scripts: they start on the next game's first frame.
	std::lock_guard lock(s_stateMutex);
	for (auto& [path, id] : s_enabled)
		id = QueueStartLocked(path);
}

std::vector<ScriptStatus> GetScripts()
{
	std::lock_guard lock(s_stateMutex);
	std::vector<ScriptStatus> result;
	for (const auto& [id, script] : s_scripts)
		result.push_back(script.status);
	return result;
}

std::vector<std::string> DrainLog()
{
	std::lock_guard lock(s_stateMutex);
	std::vector<std::string> result;
	result.reserve(s_log.size());
	while (!s_log.empty())
	{
		result.emplace_back(std::move(s_log.front()));
		s_log.pop_front();
	}
	return result;
}

std::shared_ptr<const std::vector<OverlayCommand>> GetOverlay()
{
	std::lock_guard lock(s_overlayMutex);
	return s_overlay;
}

OverlayImageUsage GetOverlayImageUsage()
{
	std::lock_guard lock(s_imageMutex);
	OverlayImageUsage total;
	for (const auto& [owner, usage] : s_imageUsage)
	{
		total.images += usage.images;
		total.bytes += usage.bytes;
	}
	return total;
}

std::shared_ptr<const MeshScenes> GetMeshScenes()
{
	std::lock_guard lock(s_meshMutex);
	return s_meshList;
}

std::shared_ptr<const MeshScene> GetMeshScene()
{
	std::lock_guard lock(s_meshMutex);
	return s_meshes.empty() ? s_emptyMesh : s_meshes.begin()->second;
}

void SetProControllerProvider(ProControllerProvider provider)
{
	s_proProvider.store(provider);
}

bool IsProInputBlocked()
{
	return s_proBlockOwner.load() != 0;
}

bool ApplyControllerState(unsigned port, ControllerState& state)
{
	if (port >= s_pads.size())
		return false;
	std::lock_guard lock(s_padMutex);
	auto& pad = s_pads[port];
	const uint32_t physicalBefore = pad.physical.buttons;
	pad.physical = state;
	pad.physical.pressed = state.buttons & ~physicalBefore;
	pad.physical.released = physicalBefore & ~state.buttons;
	bool changed = false;
	if (pad.owner)
	{
		state = pad.overrideState;
		changed = true;
	}
	if (pad.owner || pad.wasOverridden)
	{
		state.pressed = state.buttons & ~pad.previousButtons;
		state.released = pad.previousButtons & ~state.buttons;
		changed = true;
	}
	pad.observed = state;
	pad.previousButtons = state.buttons;
	pad.wasOverridden = pad.owner != 0;
	return changed;
}
}
