#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace Scripting
{
struct ScriptStatus
{
	uint64_t id;
	std::filesystem::path path;
	std::string state;
	std::string error;
};

struct ControllerState
{
	uint32_t buttons = 0;
	uint32_t pressed = 0;
	uint32_t released = 0;
	float left_x = 0.0f;
	float left_y = 0.0f;
	float right_x = 0.0f;
	float right_y = 0.0f;
};

// An RGBA8 image a script loaded with overlay.load_image(). Immutable once created, so the renderer
// can read it from its own thread; it lives as long as the script keeps it or a published drawing
// names it.
struct OverlayImage
{
	uint64_t id = 0; // never reused while the process runs
	uint32_t width = 0;
	uint32_t height = 0;
	std::vector<uint8_t> pixels; // width * height * 4 bytes: straight alpha, row 0 at the top
};
// One drawing command on the script overlay canvas (kOverlayWidth x kOverlayHeight,
// letterboxed into the main window). Colors are 0xAARRGGBB, as in the Dolphin fork.
struct OverlayCommand
{
	enum class Kind : uint8_t
	{
		Line,
		Rect,
		RectFilled,
		Circle,
		CircleFilled,
		Triangle,
		TriangleFilled,
		Text,
		Image, // v: both corners, then the texture coordinates at each; color tints it
	};
	Kind kind = Kind::Line;
	float v[8]{};
	uint32_t color = 0xFFFFFFFF;
	float thickness = 1.0f;
	std::string text;
	std::shared_ptr<const OverlayImage> image; // set for every Image command
};
// World-space mesh drawn over the game picture with the game's own camera, like the
// Dolphin fork's hardware canvas meshes. Scripts upload groups once and update the
// camera each frame; the renderer projects, near-clips and depth-sorts in native code.
// A bounding sphere around kMeshChunk consecutive primitives (triangles of an occluder), made when they
// are uploaded: each frame whole chunks outside the camera's frustum or draw distance are skipped.
inline constexpr size_t kMeshChunk = 64;
struct MeshBounds
{
	float x, y, z, radius;
};
std::vector<MeshBounds> ChunkBounds(const float* positions, size_t primitives, size_t verticesPerPrimitive);
struct MeshGroup
{
	std::vector<float> positions; // x,y,z per vertex: 3 vertices per triangle, 2 per line
	std::vector<uint32_t> colors; // 0xAARRGGBB, one per triangle/line
	std::vector<MeshBounds> chunks; // one per kMeshChunk primitives
	bool lines = false;
	bool onTop = false;           // drawn after the other groups (no game depth test exists)
	float thickness = 0.0f;       // line thickness; 0 = the scene's line_thickness
	float opacity = -1.0f;        // 0-1; below 0 = the scene's fill/line opacity
	float maxDistance = 0.0f;     // draw distance; 0 = the scene's max_distance
};
struct OccluderMesh
{
	std::vector<float> positions; // x,y,z triangles
	std::vector<MeshBounds> chunks;
};
inline constexpr size_t kMeshGroups = 16;
struct MeshState
{
	bool enabled = false;
	float view[12]{};   // row-major 3x4 view matrix (camera looks down -Z)
	float proj[16]{};   // row-major 4x4 projection matrix
	bool flipY = false;
	float fillOpacity = 1.0f;
	float lineOpacity = 1.0f;
	float maxDistance = 0.0f;  // 0 = unlimited; triangles farther from the camera are skipped
	uint32_t maxTriangles = 20000;
	float lineThickness = 1.0f;
	uint32_t background = 0;   // 0xAARRGGBB painted over the game image under the mesh (free cams)
	bool occlude = false;      // hide primitives that are behind the scene's occluder triangles
	float occluderDistance = 0.0f; // occluder triangles farther than this are not used; 0 = the farthest group's
};
struct MeshScene
{
	std::array<std::shared_ptr<const MeshGroup>, kMeshGroups> groups;
	std::shared_ptr<const OccluderMesh> occluder; // triangles: depth only, never drawn
	MeshState state;
	uint64_t owner = 0;
};

inline constexpr float kOverlayWidth = 1280.0f;
inline constexpr float kOverlayHeight = 720.0f;
inline constexpr size_t kOverlayMaxCommands = 50000;
// overlay.load_image() limits; the image count and bytes are per script.
inline constexpr uint32_t kOverlayMaxImageSide = 2048;
inline constexpr size_t kOverlayMaxImages = 4096;
inline constexpr size_t kOverlayMaxImageBytes = size_t{64} * 1024 * 1024;

bool IsAvailable();
// Adds the installed scripts directory to the embedded interpreter search path.
// Call once at startup, before OnFrame. The selected script's directory is also added.
void Initialize(const std::filesystem::path& packagePath);
uint64_t QueueStart(const std::filesystem::path& path);
void QueueStop(uint64_t id);
// Folder-panel toggles, as in the Dolphin fork: an enabled script starts now (or on the
// next game's first frame) and is re-armed for every later game until it is disabled.
void SetEnabled(const std::filesystem::path& path, bool enabled);
bool IsEnabled(const std::filesystem::path& path);
// Stops the script's current run and starts a fresh one; enables it if needed.
void Restart(const std::filesystem::path& path);
// Enabled scripts with the id of their current (or most recent) run.
std::vector<std::pair<std::filesystem::path, uint64_t>> GetEnabled();
// Nonblocking cancellation before joining the PPC scheduler during title shutdown.
void RequestStopAll();
void StopAll();
// Call synchronously on the PPC thread at GX2SwapScanBuffers, never on the GPU thread.
void OnFrame();
// Ends scripts and releases their objects; the process-wide CPython runtime is retained.
void Shutdown();
std::vector<ScriptStatus> GetScripts();
std::vector<std::string> DrainLog();
// Call for each successful VPADRead sample, including the no-device channel-0 sample.
// Copies the sample for get_state() and applies an owned script override if present.
bool ApplyControllerState(unsigned port, ControllerState& state);
// Wii U Pro / Classic controllers (WPAD channels) as scripts see them: buttons use the VPAD masks
// (controller.BUTTONS), sticks are left/right. The provider returns false for an empty channel or a
// device without these buttons (a Wiimote). Registered by padscore so the scripting library itself
// does not depend on the input manager; without a provider get_pro_state() returns None.
using ProControllerProvider = bool (*)(unsigned channel, ControllerState& state);
void SetProControllerProvider(ProControllerProvider provider);
// True while a script holds Pro / Classic controller input neutral (controller.block_pro).
bool IsProInputBlocked();
// Latest drawing published by running scripts; never null. Safe from any thread.
std::shared_ptr<const std::vector<OverlayCommand>> GetOverlay();
// Images currently loaded, over all scripts.
struct OverlayImageUsage
{
	size_t images = 0;
	size_t bytes = 0;
};
OverlayImageUsage GetOverlayImageUsage();
// Each running script has its own world mesh and camera (a scene), so several scripts can draw
// meshes at once (for example the collision viewer and the collider viewer).
using MeshScenes = std::vector<std::shared_ptr<const MeshScene>>;
// Every script's latest scene, in script start order; never null. Safe from any thread.
std::shared_ptr<const MeshScenes> GetMeshScenes();
// The first script's scene (an empty, disabled scene when none); never null.
std::shared_ptr<const MeshScene> GetMeshScene();

// Code-hook snapshots: a script asks for guest memory ranges to be copied whenever the game
// executes one instruction (for example just before a registry is cleared, so the snapshot
// holds that frame's complete list). Cemu installs them as debugger breakpoints that log and
// continue (see ScriptCodeHooks.cpp); host tests install a fake backend.
struct CodeHookBackend
{
	// Arms the hook; returns false (with a reason) if the instruction is not what the script expected.
	bool (*install)(uint32_t address, int64_t expectedOpcode, std::string& error) = nullptr;
	void (*remove)(uint32_t address) = nullptr;
};
void SetCodeHookBackend(const CodeHookBackend& backend);
// Called by the backend on the PPC thread when a hooked instruction is about to execute.
// `gpr` (the 32 general registers) lets patch hooks find the object being processed.
void OnCodeHook(uint32_t address, const uint32_t* gpr = nullptr);
// The pointer over the main window, in overlay canvas coordinates (kOverlayWidth x
// kOverlayHeight over the game image), published by the renderer every frame.
struct PointerState
{
	float x = 0.0f, y = 0.0f;
	bool inside = false;   // over the game image
	bool left = false, right = false;
};
void SetPointer(const PointerState& state);
// How long the overlay took to project and draw the script meshes last frame (render thread), for mesh_stats().
void SetMeshTiming(float projectMs, float drawMs, uint32_t primitives, bool reused);
PointerState GetPointer();
// True while a script has captured the mouse (overlay.capture_mouse): the main window's clicks are
// then for the script (selecting things in the overlay), not GamePad touches for the game.
bool IsPointerCaptured();
// Removes every hook (restoring the instructions); used when a title stops.
void RemoveAllCodeHooks();

// Guest function calls (memory.call): scripts queue a call to game code; OnFrame runs the queue on the emulated
// CPU thread that called it (GX2SwapScanBuffers), after the scripts ran and with no scripting lock or the GIL
// held, so the called code may block or switch threads. Results are read on a later frame. Cemu installs the
// backend (ScriptCodeHooks.cpp); host tests install a fake one.
struct GuestCallBackend
{
	// Calls `address` with r3.. = gpr and f1.. = fpr (at most 8 each), restoring every register afterwards.
	bool (*call)(uint32_t address, const uint32_t* gpr, size_t gprCount, const double* fpr, size_t fprCount,
		uint32_t& r3, double& f1, std::string& error) = nullptr;
	// The instruction at address as the game has it (ignoring breakpoints), or -1 when unmapped.
	int64_t (*opcode)(uint32_t address) = nullptr;
	// Guest memory for strings and structures passed to calls (0 on failure), and its release.
	uint32_t (*allocate)(uint32_t size) = nullptr;
	void (*release)(uint32_t address) = nullptr;
};
void SetGuestCallBackend(const GuestCallBackend& backend);

// The running title's files (cemu.files): read through Cemu's virtual file system, as the game sees them (base, update
// and DLC merged), e.g. "/vol/content/Actor/ActorInfo.product.sbyml" or "/vol/aoc0005000c101c9400/0010/...". The file
// system has its own lock, so scripts may read from a background thread; nothing is written. Cemu installs the
// backend (ScriptCodeHooks.cpp); host tests install a fake one or none.
struct GameFileBackend
{
	bool (*read)(const std::string& path, std::vector<uint8_t>& data) = nullptr;
	// (name, is a folder) of every entry in a folder
	bool (*list)(const std::string& path, std::vector<std::pair<std::string, bool>>& entries) = nullptr;
};
void SetGameFileBackend(const GameFileBackend& backend);
inline constexpr size_t kMaxPendingCalls = 32;          // per script
inline constexpr uint32_t kMaxScratchBytes = 1u << 20;  // per script
}
