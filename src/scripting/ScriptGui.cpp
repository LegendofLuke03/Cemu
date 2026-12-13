#include "scripting/ScriptGui.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <deque>
#include <map>
#include <mutex>

namespace ScriptGui
{
namespace
{
struct Node
{
	Kind kind = Kind::Text;
	uint64_t owner = 0;
	Id parent = 0;
	std::string label;
	std::string text;
	float value = 0.0f;
	float min = 0.0f;
	float max = 1.0f;
	bool checked = false;
	bool clicked = false;
	bool visible = true;
	std::optional<uint32_t> textColor;
	std::optional<uint32_t> bgColor;
	std::string group;
	uint64_t scriptVersion = 0;
	// Window only
	std::vector<Id> children;
	bool canvas = false;
	int canvasWidth = 0, canvasHeight = 0;
	std::shared_ptr<const std::vector<Primitive>> primitives = std::make_shared<const std::vector<Primitive>>();
	uint64_t canvasGeneration = 0;
	uint64_t layoutVersion = 0;
	bool shown = true;
	CanvasInput input;
	std::optional<std::pair<float, float>> click, rightClick;
	float wheel = 0.0f;
	CanvasEdit edit;
	std::optional<CanvasEditResult> editResult;
};

struct Osd
{
	std::string text;
	uint32_t color;
	std::chrono::steady_clock::time_point expiry;
};

std::mutex s_mutex;
std::map<Id, Node> s_nodes;
std::vector<Id> s_windows; // creation order
std::deque<Osd> s_osd;
std::optional<std::string> s_clipboard;
Id s_nextId = 1;
uint64_t s_version = 1;

Node* Find(Id id)
{
	auto it = s_nodes.find(id);
	return it == s_nodes.end() ? nullptr : &it->second;
}

// Script access: the widget must exist and belong to the calling script.
Node* Owned(uint64_t owner, Id id)
{
	Node* node = Find(id);
	return node && node->owner == owner ? node : nullptr;
}

Node* OwnedWindow(uint64_t owner, Id id)
{
	Node* node = Owned(owner, id);
	return node && node->kind == Kind::Window ? node : nullptr;
}

void Touch(Node* window)
{
	if (window)
		++window->layoutVersion;
	++s_version;
}

float Clamp(float value, float min, float max)
{
	return std::max(min, std::min(max, value));
}

void RemoveNode(Id id)
{
	Node* node = Find(id);
	if (!node)
		return;
	for (Id child : node->children)
		s_nodes.erase(child);
	s_nodes.erase(id);
	s_windows.erase(std::remove(s_windows.begin(), s_windows.end(), id), s_windows.end());
}
}

Id GetOrCreateWindow(uint64_t owner, const std::string& title, std::optional<uint32_t> bgColor,
	std::optional<uint32_t> textColor, std::string& error)
{
	std::lock_guard lock(s_mutex);
	size_t count = 0;
	for (Id id : s_windows)
	{
		const Node& node = s_nodes.at(id);
		if (node.owner != owner)
			continue;
		if (node.label == title)
			return id;
		++count;
	}
	if (count >= kMaxWindowsPerOwner)
	{
		error = "A script may create at most 32 windows";
		return 0;
	}
	const Id id = s_nextId++;
	Node node;
	node.kind = Kind::Window;
	node.owner = owner;
	node.label = title;
	node.bgColor = bgColor;
	node.textColor = textColor;
	s_nodes.emplace(id, std::move(node));
	s_windows.push_back(id);
	++s_version;
	return id;
}

bool EnableCanvas(uint64_t owner, Id window, int width, int height, std::string& error)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node)
	{
		error = "Unknown window";
		return false;
	}
	if (width < 16 || height < 16 || width > 8192 || height > 8192)
	{
		error = "Canvas size must be from 16 to 8192 pixels";
		return false;
	}
	if (!node->canvas)
	{
		node->canvas = true;
		node->canvasWidth = width;
		node->canvasHeight = height;
		Touch(node);
	}
	return true;
}

Id AddChild(uint64_t owner, Id window, Kind kind, const std::string& label, const ChildOptions& options,
	std::string& error)
{
	std::lock_guard lock(s_mutex);
	Node* parent = OwnedWindow(owner, window);
	if (!parent || kind == Kind::Window)
	{
		error = "Unknown window";
		return 0;
	}
	if (parent->children.size() >= kMaxChildrenPerWindow)
	{
		error = "A window may hold at most 512 widgets";
		return 0;
	}
	if (kind == Kind::Slider && !(std::isfinite(options.min) && std::isfinite(options.max) && options.min < options.max))
	{
		error = "Slider range must be finite with min < max";
		return 0;
	}
	const Id id = s_nextId++;
	Node node;
	node.kind = kind;
	node.owner = owner;
	node.parent = window;
	node.label = label;
	node.text = options.text;
	node.min = options.min;
	node.max = options.max;
	node.value = options.min;
	node.checked = options.checked;
	node.textColor = options.textColor;
	node.bgColor = options.bgColor;
	node.group = options.group;
	s_nodes.emplace(id, std::move(node));
	parent->children.push_back(id);
	Touch(parent);
	return id;
}

bool TakeClicked(uint64_t owner, Id id)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	if (!node)
		return false;
	return std::exchange(node->clicked, false);
}

std::optional<float> GetValue(uint64_t owner, Id id)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	return node ? std::optional<float>(node->value) : std::nullopt;
}

bool SetValue(uint64_t owner, Id id, float value)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	if (!node || !std::isfinite(value))
		return false;
	node->value = node->kind == Kind::Slider ? Clamp(value, node->min, node->max) : value;
	++node->scriptVersion;
	++s_version;
	return true;
}

bool SetRange(uint64_t owner, Id id, float min, float max)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	if (!node || node->kind != Kind::Slider || !std::isfinite(min) || !std::isfinite(max) || !(min < max))
		return false;
	node->min = min;
	node->max = max;
	node->value = Clamp(node->value, min, max);
	++node->scriptVersion;
	++s_version;
	return true;
}

std::optional<bool> GetChecked(uint64_t owner, Id id)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	return node ? std::optional<bool>(node->checked) : std::nullopt;
}

bool SetChecked(uint64_t owner, Id id, bool checked)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	if (!node)
		return false;
	if (node->checked != checked)
	{
		node->checked = checked;
		++s_version;
	}
	return true;
}

std::optional<std::string> GetText(uint64_t owner, Id id)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	return node ? std::optional<std::string>(node->text) : std::nullopt;
}

bool SetText(uint64_t owner, Id id, const std::string& text)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	if (!node)
		return false;
	if (node->text != text)
	{
		node->text = text;
		++node->scriptVersion;
		++s_version;
	}
	return true;
}

std::optional<bool> GetVisible(uint64_t owner, Id id)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	return node ? std::optional<bool>(node->visible) : std::nullopt;
}

bool SetVisible(uint64_t owner, Id id, bool visible)
{
	std::lock_guard lock(s_mutex);
	Node* node = Owned(owner, id);
	if (!node)
		return false;
	if (node->visible != visible)
	{
		node->visible = visible;
		Touch(Find(node->parent));
	}
	return true;
}

bool CommitCanvas(uint64_t owner, Id window, std::vector<Primitive> primitives)
{
	auto shared = std::make_shared<const std::vector<Primitive>>(std::move(primitives));
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node || !node->canvas)
		return false;
	node->primitives = std::move(shared);
	++node->canvasGeneration;
	++s_version;
	return true;
}

std::optional<std::pair<int, int>> CanvasSize(uint64_t owner, Id window)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node || !node->canvas)
		return std::nullopt;
	return std::make_pair(node->canvasWidth, node->canvasHeight);
}

std::optional<CanvasInput> GetCanvasInput(uint64_t owner, Id window)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	return node && node->canvas ? std::optional<CanvasInput>(node->input) : std::nullopt;
}

std::optional<std::pair<float, float>> TakeCanvasClick(uint64_t owner, Id window, bool right)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node)
		return std::nullopt;
	return std::exchange(right ? node->rightClick : node->click, std::nullopt);
}

float TakeCanvasWheel(uint64_t owner, Id window)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	return node ? std::exchange(node->wheel, 0.0f) : 0.0f;
}

uint64_t BeginCanvasEdit(uint64_t owner, Id window, float x, float y, float w, float h, const std::string& text)
{
	static uint64_t s_editSeq = 0;
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node || !node->canvas || !std::isfinite(x) || !std::isfinite(y) || !(w > 0.0f) || !(h > 0.0f))
		return 0;
	node->edit = CanvasEdit{++s_editSeq, true, x, y, w, h, text.substr(0, 4096)};
	node->editResult.reset();
	++s_version;
	return node->edit.seq;
}

bool CancelCanvasEdit(uint64_t owner, Id window)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node || !node->edit.active)
		return false;
	node->edit.active = false;
	++s_version;
	return true;
}

std::optional<CanvasEditResult> TakeCanvasEdit(uint64_t owner, Id window)
{
	std::lock_guard lock(s_mutex);
	Node* node = OwnedWindow(owner, window);
	if (!node)
		return std::nullopt;
	return std::exchange(node->editResult, std::nullopt);
}

void AddOsdMessage(const std::string& text, uint32_t durationMs, uint32_t color)
{
	std::lock_guard lock(s_mutex);
	if (s_osd.size() >= 32)
		s_osd.pop_front();
	s_osd.push_back({text.substr(0, 512), color,
		std::chrono::steady_clock::now() + std::chrono::milliseconds(std::min<uint32_t>(durationMs, 600000))});
}

void ClearOsdMessages()
{
	std::lock_guard lock(s_mutex);
	s_osd.clear();
}

void SetClipboard(const std::string& text)
{
	std::lock_guard lock(s_mutex);
	s_clipboard = text.substr(0, 1 << 20);
}

void RemoveOwner(uint64_t owner)
{
	std::lock_guard lock(s_mutex);
	const auto windows = s_windows;
	for (Id id : windows)
		if (s_nodes.at(id).owner == owner)
			RemoveNode(id);
	++s_version;
}

void Reset()
{
	std::lock_guard lock(s_mutex);
	s_nodes.clear();
	s_windows.clear();
	s_osd.clear();
	s_clipboard.reset();
	++s_version;
}

uint64_t Version()
{
	std::lock_guard lock(s_mutex);
	return s_version;
}

std::vector<WindowInfo> Snapshot()
{
	std::lock_guard lock(s_mutex);
	std::vector<WindowInfo> result;
	result.reserve(s_windows.size());
	for (Id id : s_windows)
	{
		const Node& node = s_nodes.at(id);
		WindowInfo info;
		info.id = id;
		info.owner = node.owner;
		info.title = node.label;
		info.textColor = node.textColor;
		info.bgColor = node.bgColor;
		info.canvas = node.canvas;
		info.canvasWidth = node.canvasWidth;
		info.canvasHeight = node.canvasHeight;
		info.canvasGeneration = node.canvasGeneration;
		info.layoutVersion = node.layoutVersion;
		info.shown = node.shown;
		info.edit = node.edit;
		for (Id childId : node.children)
		{
			const Node& child = s_nodes.at(childId);
			info.children.push_back({childId, child.kind, child.label, child.text, child.value, child.min, child.max,
				child.checked, child.visible, child.textColor, child.bgColor, child.group, child.scriptVersion});
		}
		result.push_back(std::move(info));
	}
	return result;
}

std::shared_ptr<const std::vector<Primitive>> CanvasPrimitives(Id window, uint64_t& generation)
{
	std::lock_guard lock(s_mutex);
	Node* node = Find(window);
	if (!node || node->kind != Kind::Window)
	{
		generation = 0;
		return std::make_shared<const std::vector<Primitive>>();
	}
	generation = node->canvasGeneration;
	return node->primitives;
}

void UiClicked(Id id)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(id))
		node->clicked = true;
}

void UiSetChecked(Id id, bool checked)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(id))
		node->checked = checked;
}

void UiSetValue(Id id, float value)
{
	std::lock_guard lock(s_mutex);
	Node* node = Find(id);
	if (node && std::isfinite(value))
		node->value = node->kind == Kind::Slider ? Clamp(value, node->min, node->max) : value;
}

void UiSetText(Id id, const std::string& text)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(id))
		node->text = text;
}

void UiWindowClosed(Id window)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(window); node && node->shown)
	{
		node->shown = false;
		node->input = {};
		++s_version;
	}
}

void UiShowAllWindows()
{
	std::lock_guard lock(s_mutex);
	for (Id id : s_windows)
		s_nodes.at(id).shown = true;
	++s_version;
}

void UiCanvasSize(Id window, int width, int height)
{
	std::lock_guard lock(s_mutex);
	Node* node = Find(window);
	if (node && node->canvas && width > 0 && height > 0)
	{
		node->canvasWidth = width;
		node->canvasHeight = height;
	}
}

void UiCanvasMouse(Id window, float x, float y, bool inside)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(window))
	{
		node->input.mouseX = x;
		node->input.mouseY = y;
		node->input.inside = inside;
	}
}

void UiCanvasButtons(Id window, bool left, bool right)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(window))
	{
		node->input.leftDown = left;
		node->input.rightDown = right;
	}
}

void UiCanvasClick(Id window, float x, float y, bool right)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(window))
		(right ? node->rightClick : node->click) = std::make_pair(x, y);
}

void UiCanvasKeys(Id window, uint32_t keyMask)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(window))
		node->input.keyMask = keyMask;
}

void UiCanvasEditDone(Id window, uint64_t seq, bool committed, const std::string& text)
{
	std::lock_guard lock(s_mutex);
	Node* node = Find(window);
	if (!node || !node->edit.active || node->edit.seq != seq)
		return;
	node->edit.active = false;
	node->editResult = CanvasEditResult{seq, committed, text.substr(0, 4096)};
	++s_version;
}

void UiCanvasWheel(Id window, float notches)
{
	std::lock_guard lock(s_mutex);
	if (Node* node = Find(window); node && std::isfinite(notches))
		node->wheel += notches;
}

std::vector<OsdMessage> ActiveOsdMessages()
{
	std::lock_guard lock(s_mutex);
	const auto now = std::chrono::steady_clock::now();
	while (!s_osd.empty() && s_osd.front().expiry <= now)
		s_osd.pop_front();
	std::vector<OsdMessage> result;
	for (const auto& message : s_osd)
		if (message.expiry > now)
			result.push_back({message.text, message.color});
	return result;
}

bool TakeClipboard(std::string& text)
{
	std::lock_guard lock(s_mutex);
	if (!s_clipboard)
		return false;
	text = std::move(*s_clipboard);
	s_clipboard.reset();
	return true;
}
}
