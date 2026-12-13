#pragma once

#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

// Retained script GUI state shared by Python (emulated CPU thread) and the wx
// window manager (main thread). Mirrors the Dolphin fork's API::Gui windows:
// form widgets plus an optional freeform canvas that scripts redraw and commit.
// Every function locks internally; none calls back into Python or wx.
namespace ScriptGui
{
using Id = uint64_t;

enum class Kind : uint8_t
{
	Window,
	Button,
	Slider,
	Text,
	Checkbox,
	InputText,
};

// One canvas draw command. Points are canvas pixels; colors are 0xAARRGGBB.
// Text is positioned at its baseline, as in the Dolphin fork's Qt canvas.
struct Primitive
{
	enum class Type : uint8_t
	{
		Line,
		Rect,
		RectFilled,
		Circle,
		CircleFilled,
		Triangle,
		TriangleFilled,
		Text,
	};
	Type type = Type::Line;
	float p[6]{};
	float radius = 0.0f;
	float thickness = 1.0f;
	float rounding = 0.0f;
	uint32_t color = 0xFFFFFFFF;
	std::string text;
	float textSize = 13.0f;
	std::string font;
	bool bold = false;
};

struct ChildOptions
{
	std::optional<uint32_t> textColor;
	std::optional<uint32_t> bgColor;
	std::string group;
	float min = 0.0f;
	float max = 1.0f;
	bool checked = false;
	std::string text;
};

struct ChildInfo
{
	Id id = 0;
	Kind kind = Kind::Text;
	std::string label;
	std::string text;
	float value = 0.0f;
	float min = 0.0f;
	float max = 1.0f;
	bool checked = false;
	bool visible = true;
	std::optional<uint32_t> textColor;
	std::optional<uint32_t> bgColor;
	std::string group;
	uint64_t scriptVersion = 0; // bumps when the script writes value/text
};

// An inline text editor the script asked the UI to open over its canvas (cell editing).
struct CanvasEdit
{
	uint64_t seq = 0;     // 0 = none
	bool active = false;
	float x = 0.0f, y = 0.0f, w = 0.0f, h = 0.0f; // canvas pixels
	std::string text;
};
struct CanvasEditResult
{
	uint64_t seq = 0;
	bool committed = false; // false: cancelled (Escape)
	std::string text;
};

struct WindowInfo
{
	Id id = 0;
	uint64_t owner = 0;
	std::string title;
	std::vector<ChildInfo> children;
	std::optional<uint32_t> textColor;
	std::optional<uint32_t> bgColor;
	bool canvas = false;
	int canvasWidth = 0;
	int canvasHeight = 0;
	uint64_t canvasGeneration = 0;
	uint64_t layoutVersion = 0; // bumps when children are added or shown/hidden
	bool shown = true;          // false after the user closes it, until reshown
	CanvasEdit edit;
};

struct CanvasInput
{
	float mouseX = 0.0f, mouseY = 0.0f;
	bool inside = false;
	bool leftDown = false, rightDown = false;
	uint32_t keyMask = 0; // W=1, A=2, S=4, D=8, Space=16, Shift=32
};

struct OsdMessage
{
	std::string text;
	uint32_t color;
};

inline constexpr size_t kMaxWindowsPerOwner = 32;
inline constexpr size_t kMaxChildrenPerWindow = 512;
inline constexpr size_t kMaxPrimitives = 100000;

// ---- script side; `owner` is the calling script id and must own the widget ----
// Returns the existing window when the same script asks for the same title again.
Id GetOrCreateWindow(uint64_t owner, const std::string& title, std::optional<uint32_t> bgColor,
	std::optional<uint32_t> textColor, std::string& error);
bool EnableCanvas(uint64_t owner, Id window, int width, int height, std::string& error);
Id AddChild(uint64_t owner, Id window, Kind kind, const std::string& label, const ChildOptions& options,
	std::string& error);
bool TakeClicked(uint64_t owner, Id id);
std::optional<float> GetValue(uint64_t owner, Id id);
bool SetValue(uint64_t owner, Id id, float value);
bool SetRange(uint64_t owner, Id id, float min, float max);
std::optional<bool> GetChecked(uint64_t owner, Id id);
bool SetChecked(uint64_t owner, Id id, bool checked);
std::optional<std::string> GetText(uint64_t owner, Id id);
bool SetText(uint64_t owner, Id id, const std::string& text);
std::optional<bool> GetVisible(uint64_t owner, Id id);
bool SetVisible(uint64_t owner, Id id, bool visible);
bool CommitCanvas(uint64_t owner, Id window, std::vector<Primitive> primitives);
std::optional<std::pair<int, int>> CanvasSize(uint64_t owner, Id window);
std::optional<CanvasInput> GetCanvasInput(uint64_t owner, Id window);
// Consume latched input: click / right click as canvas positions, wheel as notches.
std::optional<std::pair<float, float>> TakeCanvasClick(uint64_t owner, Id window, bool right);
float TakeCanvasWheel(uint64_t owner, Id window);
// Opens (or moves) the inline editor; returns its sequence number, 0 on failure.
uint64_t BeginCanvasEdit(uint64_t owner, Id window, float x, float y, float w, float h, const std::string& text);
bool CancelCanvasEdit(uint64_t owner, Id window);
std::optional<CanvasEditResult> TakeCanvasEdit(uint64_t owner, Id window);
void AddOsdMessage(const std::string& text, uint32_t durationMs, uint32_t color);
void ClearOsdMessages();
void SetClipboard(const std::string& text);
// Script stopped: drop its windows and widgets.
void RemoveOwner(uint64_t owner);
void Reset();

// ---- UI side ----
uint64_t Version(); // changes whenever the window/widget model changes
std::vector<WindowInfo> Snapshot();
std::shared_ptr<const std::vector<Primitive>> CanvasPrimitives(Id window, uint64_t& generation);
void UiClicked(Id id);
void UiSetChecked(Id id, bool checked);
void UiSetValue(Id id, float value);
void UiSetText(Id id, const std::string& text);
void UiWindowClosed(Id window);
void UiShowAllWindows();
void UiCanvasSize(Id window, int width, int height);
void UiCanvasMouse(Id window, float x, float y, bool inside);
void UiCanvasButtons(Id window, bool left, bool right);
void UiCanvasClick(Id window, float x, float y, bool right);
void UiCanvasKeys(Id window, uint32_t keyMask);
void UiCanvasWheel(Id window, float notches);
// The user pressed Enter / left the editor (committed) or pressed Escape (cancelled).
void UiCanvasEditDone(Id window, uint64_t seq, bool committed, const std::string& text);
std::vector<OsdMessage> ActiveOsdMessages();
bool TakeClipboard(std::string& text);
}
