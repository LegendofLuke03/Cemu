// Runs the actual C++/CPython runtime and memory checks against a synthetic MMU.
// This tests host behavior only; it is not live Wii U or Wind Waker validation.
#include "scripting/Scripting.h"
#include "scripting/GuestMemory.h"
#include "scripting/ScriptGui.h"
#include "scripting/MeshProjector.h"
#include "Cafe/HW/MMU/MMU.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <thread>
#include <sys/mman.h>
#include <unistd.h>

uint8_t* memory_base;
namespace
{
std::vector<MMURange> s_regions{
	{0x10000000, 0x1000, MMU_MEM_AREA_ID::MEM2_DATA, "test RAM"},
	{0x10001000, 0x1000, MMU_MEM_AREA_ID::MEM2_DATA, "adjacent RAM"},
	{0x02000000, 0x1000, MMU_MEM_AREA_ID::CODE_MAIN, "test code"},
	{0x0e000000, 0x1000, MMU_MEM_AREA_ID::CEMU_PRIVATE, "private"},
	{0x11000000, 0x1000, MMU_MEM_AREA_ID::MEM2_DATA, "unmapped", false},
	{0xfffff000, 0x1000, MMU_MEM_AREA_ID::MEM2_DATA, "top of address space"},
	// Zeroed WWHD globals (0x101xxxxx-0x104xxxxx) so the bundled scripts can load.
	{0x10100000, 0x500000, MMU_MEM_AREA_ID::MEM2_DATA, "test game globals"},
};
std::filesystem::path s_temp;

uint64_t Run(const char* name, const char* source)
{
	auto path = s_temp / name;
	std::ofstream(path) << source;
	const auto id = Scripting::QueueStart(path);
	Scripting::OnFrame();
	return id;
}

Scripting::ScriptStatus Status(uint64_t id)
{
	for (const auto& status : Scripting::GetScripts())
		if (status.id == id)
			return status;
	std::abort();
}

void ExpectState(uint64_t id, const char* expected)
{
	const auto status = Status(id);
	if (status.state != expected)
	{
		std::cerr << "Unexpected state: " << status.state << " (expected " << expected << ")\n" << status.error;
		for (const auto& line : Scripting::DrainLog())
			std::cerr << line;
		std::abort();
	}
}
}

std::vector<MMURange*> memory_getMMURanges()
{
	std::vector<MMURange*> result;
	for (auto& region : s_regions)
		result.push_back(&region);
	return result;
}

int main()
{
	const uint64_t addressSpaceSize = 0x100000000;
	memory_base = static_cast<uint8_t*>(mmap(nullptr, addressSpaceSize, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0));
	assert(memory_base != MAP_FAILED);
	const uint64_t pageSize = static_cast<uint64_t>(sysconf(_SC_PAGESIZE));
	for (const auto& region : s_regions)
		if (region.mapped)
		{
			const uint64_t start = uint64_t{region.address} & ~(pageSize - 1);
			const uint64_t end = (uint64_t{region.address} + region.size + pageSize - 1) & ~(pageSize - 1);
			assert(mprotect(memory_base + start, end - start, PROT_READ | PROT_WRITE) == 0);
		}
	char directory[] = "/tmp/cemu-scripting-test-XXXXXX";
	s_temp = mkdtemp(directory);
	Scripting::Initialize(s_temp);

	std::string error;
	std::array<uint8_t, 8> data{};
	assert(!GuestMemory::Read(0x10000000, data.data(), data.size(), error));
	GuestMemory::SetTitleActive(true);
	assert(GuestMemory::Read(0x10000ffc, data.data(), data.size(), error));
	assert(!GuestMemory::Read(0x10001ffc, data.data(), data.size(), error));
	assert(!GuestMemory::Read(0x11000000, data.data(), 1, error));
	assert(!GuestMemory::Read(0x0e000000, data.data(), 1, error));
	assert(GuestMemory::Read(0xfffffffc, data.data(), 4, error));
	assert(!GuestMemory::Read(0xfffffffc, data.data(), 5, error));
	assert(!GuestMemory::Write(0x02000000, data.data(), 1, error));
	assert(GuestMemory::Read(0x02000000, data.data(), 1, error));
	std::memset(memory_base + 0x10001ffc, 0x55, 4);
	assert(!GuestMemory::Write(0x10001ffc, data.data(), 8, error));
	assert(memory_base[0x10001ffc] == 0x55);

	const auto typed = Run("typed.py", R"PY(
from cemu import memory, event, get_game_info
assert get_game_info()['rpx_hash'] == 0xb1c033dd
memory.write_u32(0x10000000, 0x12345678)
assert memory.read_u32(0x10000000) == 0x12345678
assert memory.read_bytes(0x10000000, 4) == b'\x12\x34\x56\x78'
memory.write_s16(0x10000004, -32000)
assert memory.read_s16(0x10000004) == -32000
memory.write_f32(0x10000008, 1.5)
assert memory.read_f32(0x10000008) == 1.5
for address in (-1, 0x100000000):
    try:
        memory.read_u8(address)
    except (ValueError, OverflowError):
        pass
    else:
        raise AssertionError('out of range address accepted')
await event.frameadvance(2)
memory.write_u8(0x1000000c, 99)
)PY");
	ExpectState(typed, "running");
	assert(memory_base[0x1000000c] == 0);
	Scripting::OnFrame();
	assert(memory_base[0x1000000c] == 0);
	Scripting::OnFrame();
	assert(memory_base[0x1000000c] == 99);
	ExpectState(typed, "finished");

	const auto callback = Run("callback.py", R"PY(
from cemu import memory, event
@event.on_frameadvance
def update():
    memory.write_u8(0x10000010, memory.read_u8(0x10000010) + 1)
@event.on_stop
def close():
    memory.write_u8(0x10000011, 77)
)PY");
	assert(memory_base[0x10000010] == 0); // registration frame is never dispatched twice
	Scripting::OnFrame();
	assert(memory_base[0x10000010] == 1);
	Scripting::QueueStop(callback);
	Scripting::OnFrame();
	ExpectState(callback, "stopped");
	assert(memory_base[0x10000011] == 77);

	// Helper modules from the script folder are cached in the shared interpreter; when one is
	// edited, the next script start imports fresh copies of that folder's modules.
	{
		const auto package = s_temp / "helperpkg";
		std::filesystem::create_directories(package);
		std::ofstream(package / "__init__.py") << "";
		std::ofstream(package / "values.py") << "VALUE = 1\n";
		const char* source = "from helperpkg import values\nfrom cemu import memory\n"
			"memory.write_u8(0x10000020, values.VALUE)\n";
		ExpectState(Run("reload1.py", source), "finished");
		assert(memory_base[0x10000020] == 1);
		ExpectState(Run("reload2.py", source), "finished"); // unchanged: the cached module is reused
		assert(memory_base[0x10000020] == 1);
		std::ofstream(package / "values.py") << "VALUE = 2\n";
		std::filesystem::last_write_time(package / "values.py",
			std::filesystem::last_write_time(package / "values.py") + std::chrono::seconds(5));
		ExpectState(Run("reload3.py", source), "finished");
		assert(memory_base[0x10000020] == 2);
	}

	const auto asyncFailure = Run("async_cleanup.py", R"PY(
from cemu import memory, event
@event.on_frameadvance
async def failing():
    await event.frameadvance()
    raise ValueError('one task failed')
@event.on_frameadvance
async def pending():
    try:
        await event.frameadvance(10)
    finally:
        memory.write_u8(0x10000012, 88)
)PY");
	Scripting::OnFrame();
	Scripting::OnFrame();
	ExpectState(asyncFailure, "error");
	assert(memory_base[0x10000012] == 88); // later tasks still receive close/finally

	const auto failure = Run("failure.py", "raise SystemExit('this must not exit Cemu')\n");
	ExpectState(failure, "error");
	const auto begin = std::chrono::steady_clock::now();
	const auto infinite = Run("infinite.py", "while True:\n    pass\n");
	ExpectState(infinite, "error");
	assert(Status(infinite).error.find("TimeoutError") != std::string::npos);
	assert(std::chrono::steady_clock::now() - begin < std::chrono::seconds(3));

	const auto padScript = Run("pad.py", R"PY(
from cemu import controller, event
controller.set_state(0, buttons=controller.BUTTONS['A'], left_x=0.25)
while True:
    await event.frameadvance()
)PY");
	Scripting::ControllerState pad;
	assert(Scripting::ApplyControllerState(0, pad));
	assert(pad.buttons == 0x8000 && pad.pressed == 0x8000 && pad.left_x == 0.25f);
	assert(Scripting::ApplyControllerState(0, pad));
	assert(pad.pressed == 0);
	Scripting::QueueStop(padScript);
	Scripting::OnFrame();
	pad = {};
	assert(Scripting::ApplyControllerState(0, pad));
	assert(pad.buttons == 0 && pad.released == 0x8000);

	const auto drawing = Run("overlay.py", R"PY(
from cemu import overlay, event
overlay.line((0, 0), (10, 20), 0xFF00FF00, 2)
overlay.text((5, 6), 0x80FFFFFF, 'Link', size=20, bold=True)
for bad in (lambda: overlay.line((0, 0), (float('nan'), 1)),
            lambda: overlay.circle((0, 0), 1, color=-1),
            lambda: overlay.text((0, 0), 0xFFFFFFFF, 'x', size=500)):
    try:
        bad()
    except ValueError:
        pass
    else:
        raise AssertionError('invalid overlay command accepted')
assert overlay.command_count() == 2
while True:
    await event.frameadvance()
    overlay.clear()
    overlay.circle_filled((640, 360), 8, 0xFFFF0000)
)PY");
	ExpectState(drawing, "running");
	{
		const auto commands = Scripting::GetOverlay();
		assert(commands->size() == 2);
		assert((*commands)[0].kind == Scripting::OverlayCommand::Kind::Line);
		assert((*commands)[0].v[3] == 20.0f && (*commands)[0].thickness == 2.0f && (*commands)[0].color == 0xFF00FF00);
		assert((*commands)[1].kind == Scripting::OverlayCommand::Kind::Text);
		assert((*commands)[1].text == "Link" && (*commands)[1].v[2] == 20.0f && (*commands)[1].color == 0x80FFFFFF);
		assert((*commands)[1].v[3] == 1.0f); // bold
	}
	Scripting::OnFrame();
	assert(Scripting::GetOverlay()->size() == 1);
	assert(Scripting::GetOverlay()->front().kind == Scripting::OverlayCommand::Kind::CircleFilled);
	Scripting::QueueStop(drawing);
	Scripting::OnFrame();
	ExpectState(drawing, "stopped");
	assert(Scripting::GetOverlay()->empty()); // a stopped script's drawing disappears

	// Overlay images: pixels are copied once, drawn in command order, and released when freed or when
	// their script stops. A drawing that still names a freed image is harmless.
	assert(Scripting::GetOverlayImageUsage().images == 0);
	const auto images = Run("images.py", R"PY(
from array import array
from cemu import overlay, event
assert all(hasattr(overlay, name) for name in ('load_image', 'free_image', 'image'))
pixels = bytearray([255, 0, 0, 255, 0, 0, 255, 128])
pair = overlay.load_image(2, 1, pixels)
pixels[0] = 7                                            # the image keeps its own copy
white = overlay.load_image(1, 1, array('I', [0xFFFFFFFF]))
view = overlay.load_image(1, 2, memoryview(bytes(range(8))))
assert len({pair, white, view}) == 3 and all(type(i) is int and i > 0 for i in (pair, white, view))
overlay.rect_filled((0, 0), (1280, 720), 0xFF101010)
overlay.image(pair, (10, 20), (110, 70))
overlay.line((0, 0), (1, 1))
overlay.image(id=view, a=(1, 2), b=(3, 4), uv0=(0.25, 0.5), uv1=(1, -2), color=0x80FF00FF)
nan, inf = float('nan'), float('inf')
def rejects(errors, call, *args, **kwargs):
    try:
        call(*args, **kwargs)
    except errors:
        return
    raise AssertionError('accepted: %r %r' % (args, kwargs))
for width, height in ((0, 1), (1, 0), (-1, 1), (2049, 1), (1, 2049), (1 << 40, 1)):
    rejects(ValueError, overlay.load_image, width, height, b'\0' * 4)
for width, height in ((1.0, 1), (1, True), ('1', 1), (None, 1)):
    rejects(TypeError, overlay.load_image, width, height, b'\0' * 4)
for wrong in (b'', b'\0' * 3, b'\0' * 5, array('I', [0, 0])):
    rejects(ValueError, overlay.load_image, 1, 1, wrong)
for wrong in ('abcd', 4, None, [0, 0, 0, 0]):
    rejects(TypeError, overlay.load_image, 1, 1, wrong)
rejects((ValueError, BufferError), overlay.load_image, 1, 1, memoryview(bytes(8))[::2])
for bad in (0, -1, view + 1, 1 << 70):
    rejects(ValueError, overlay.image, bad, (0, 0), (1, 1))
    rejects(ValueError, overlay.free_image, bad)
for bad in (True, 1.0, '1', None):
    rejects(TypeError, overlay.image, bad, (0, 0), (1, 1))
    rejects(TypeError, overlay.free_image, bad)
for bad in (nan, inf, -inf, 1e39):                       # 1e39 does not fit a 32-bit float
    rejects(ValueError, overlay.image, pair, (bad, 0), (1, 1))
    rejects(ValueError, overlay.image, pair, (0, 0), (1, bad))
    rejects(ValueError, overlay.image, pair, (0, 0), (1, 1), (bad, 0))
    rejects(ValueError, overlay.image, pair, (0, 0), (1, 1), (0, 0), (0, bad))
for bad in (-1, 1 << 32, True, 1.0):
    rejects(ValueError, overlay.image, pair, (0, 0), (1, 1), color=bad)
rejects(TypeError, overlay.image, pair, 5, (1, 1))
assert overlay.command_count() == 4
await event.frameadvance()
overlay.free_image(pair)                                 # the retained command list still names it
rejects(ValueError, overlay.free_image, pair)
rejects(ValueError, overlay.image, pair, (0, 0), (1, 1))
assert overlay.command_count() == 4
await event.frameadvance()
overlay.clear()
overlay.image(view, (0, 0), (8, 8))
while True:
    await event.frameadvance()
)PY");
	ExpectState(images, "running");
	using OverlayKind = Scripting::OverlayCommand::Kind;
	std::weak_ptr<const Scripting::OverlayImage> freedImage, keptImage;
	{
		assert(Scripting::GetOverlayImageUsage().images == 3 && Scripting::GetOverlayImageUsage().bytes == 20);
		const auto commands = Scripting::GetOverlay();
		assert(commands->size() == 4);
		assert((*commands)[0].kind == OverlayKind::RectFilled && !(*commands)[0].image);
		const auto& first = (*commands)[1];
		assert(first.kind == OverlayKind::Image && first.color == 0xFFFFFFFF && first.image);
		assert(first.v[0] == 10.0f && first.v[1] == 20.0f && first.v[2] == 110.0f && first.v[3] == 70.0f);
		assert(first.v[4] == 0.0f && first.v[5] == 0.0f && first.v[6] == 1.0f && first.v[7] == 1.0f);
		assert(first.image->width == 2 && first.image->height == 1 && first.image->id != 0);
		assert((first.image->pixels == std::vector<uint8_t>{255, 0, 0, 255, 0, 0, 255, 128}));
		assert((*commands)[2].kind == OverlayKind::Line);
		const auto& second = (*commands)[3];
		assert(second.kind == OverlayKind::Image && second.color == 0x80FF00FF && second.image->id != first.image->id);
		assert(second.v[4] == 0.25f && second.v[5] == 0.5f && second.v[6] == 1.0f && second.v[7] == -2.0f);
		assert(second.image->width == 1 && second.image->height == 2 && second.image->pixels[7] == 7);
		freedImage = first.image;
		keptImage = second.image;
		// Another script cannot draw or free these ids, and a failing script's images go with it.
		const auto otherImages = Run("images_other.py", R"PY(
from cemu import overlay
own = overlay.load_image(1, 1, b'\1\2\3\4')
for other in range(own - 10, own):
    for call in (lambda: overlay.image(other, (0, 0), (1, 1)), lambda: overlay.free_image(other)):
        try:
            call()
        except ValueError:
            pass
        else:
            raise SystemExit('used another script\'s image')
overlay.image(own, (0, 0), (1, 1))
raise RuntimeError('expected failure')
)PY");
		ExpectState(otherImages, "error");
		assert(Status(otherImages).error.find("expected failure") != std::string::npos);
		assert(Scripting::GetOverlayImageUsage().images == 2); // images.py's frame ran too: it freed `pair`
		// The old drawing is still held here, as by a renderer in the middle of a frame.
		assert(!freedImage.expired() && first.image->pixels.size() == 8);
		const auto republished = Scripting::GetOverlay();
		assert(republished->size() == 3 && (*republished)[1].kind == OverlayKind::Line);
		assert((*republished)[2].kind == OverlayKind::Image && (*republished)[2].image == second.image);
	}
	assert(freedImage.expired() && !keptImage.expired());
	Scripting::OnFrame();
	assert(Scripting::GetOverlay()->size() == 1 && Scripting::GetOverlay()->front().image == keptImage.lock());
	Scripting::QueueStop(images);
	Scripting::OnFrame();
	ExpectState(images, "stopped");
	assert(Scripting::GetOverlay()->empty() && keptImage.expired());
	assert(Scripting::GetOverlayImageUsage().images == 0 && Scripting::GetOverlayImageUsage().bytes == 0);

	// Per-script limits, and a drawing published without its images (freed in the same frame).
	const auto imageLimits = Run("image_limits.py", R"PY(
from cemu import overlay, event
def limited(width, height, data):
    try:
        overlay.load_image(width, height, data)
    except RuntimeError as error:
        assert 'limit' in str(error), error
    else:
        raise AssertionError('overlay image limit not enforced')
full = bytes(2048 * 2048 * 4)
large = []
for _ in range(4):
    large.append(overlay.load_image(2048, 2048, full))
    await event.frameadvance()
limited(1, 1, b'\0' * 4)                                 # 64 MiB in use
overlay.image(large[0], (0, 0), (10, 10))
overlay.free_image(large.pop(0))
small = [overlay.load_image(1, 1, b'\0' * 4)]
limited(2048, 2048, full)
for image in large:
    overlay.free_image(image)
await event.frameadvance()
while len(small) < 4096:
    small.extend(overlay.load_image(1, 1, b'\0' * 4) for _ in range(min(256, 4096 - len(small))))
    await event.frameadvance()
limited(1, 1, b'\0' * 4)
overlay.free_image(small.pop())
small.append(overlay.load_image(1, 1, b'\1' * 4))
assert len(set(small)) == 4096 and not set(small) & set(large)
overlay.clear()
overlay.image(small[-1], (0, 0), (1, 1))
event.on_stop(lambda: (overlay.free_image(small.pop()), overlay.load_image(1, 1, b'\2' * 4)))
while True:
    await event.frameadvance()
)PY");
	for (int frame = 0; frame < 4; ++frame)
		Scripting::OnFrame();
	ExpectState(imageLimits, "running");
	assert(Scripting::GetOverlayImageUsage().images == 1 && Scripting::GetOverlay()->empty());
	for (int frame = 0; frame < 20; ++frame)
		Scripting::OnFrame();
	ExpectState(imageLimits, "running");
	assert(Scripting::GetOverlayImageUsage().images == 4096 && Scripting::GetOverlayImageUsage().bytes == 4096 * 4);
	assert(Scripting::GetOverlay()->size() == 1 && Scripting::GetOverlay()->front().image->pixels[0] == 1);
	Scripting::QueueStop(imageLimits);
	Scripting::OnFrame();
	ExpectState(imageLimits, "stopped"); // the image loaded while stopping is released as well
	assert(Scripting::GetOverlayImageUsage().images == 0 && Scripting::GetOverlay()->empty());

	// A renderer reading drawings on its own thread while a script loads, draws and frees every frame;
	// closing the title releases what is left.
	const auto imageChurn = Run("image_churn.py", R"PY(
from cemu import overlay, event
frame = 0
while True:
    frame += 1
    overlay.clear()
    ids = [overlay.load_image(16, 16, bytes([(frame + n) & 0xFF]) * 1024) for n in range(8)]
    for image in ids:
        overlay.image(image, (0, 0), (16, 16))
    await event.frameadvance()
    for image in ids[1:]:
        overlay.free_image(image)
    if frame % 2:
        overlay.free_image(ids[0])
)PY");
	{
		std::atomic_bool done{false};
		std::atomic_uint64_t drawn{0};
		std::thread renderer([&] {
			while (!done)
			{
				const auto commands = Scripting::GetOverlay();
				for (const auto& command : *commands)
				{
					assert(command.kind == OverlayKind::Image && command.image && command.image->pixels.size() == 1024);
					assert(std::all_of(command.image->pixels.begin(), command.image->pixels.end(),
						[&](uint8_t value) { return value == command.image->pixels[0]; }));
					++drawn;
				}
			}
		});
		for (int frame = 0; frame < 300; ++frame)
			Scripting::OnFrame();
		done = true;
		renderer.join();
		assert(drawn > 0);
		ExpectState(imageChurn, "running");
		assert(Scripting::GetOverlay()->size() >= 8 && Scripting::GetOverlayImageUsage().images > 100);
		std::weak_ptr<const Scripting::OverlayImage> last = Scripting::GetOverlay()->front().image;
		Scripting::StopAll();
		ExpectState(imageChurn, "stopped");
		assert(last.expired() && Scripting::GetOverlayImageUsage().images == 0 && Scripting::GetOverlay()->empty());
	}

	// cemu.gui: windows, widgets, a canvas, pointer input, OSD and per-script ownership.
	const auto window = Run("window.py", R"PY(
from cemu import gui, event
win = gui.window('Inspector', style='ignored QSS')
assert gui.window('Inspector')._id == win._id  # same title, same window
canvas = win.canvas(640, 240)
assert (canvas.width, canvas.height) == (640, 240)
box = win.checkbox('Current room only', True, group='Filters')
button = win.button('Copy address')
slider = win.slider_float('Distance', 0, 100)
search = win.input_text('Search', 'takara')
label = win.text('ready')
slider.value = 250  # clamped to the range
assert slider.value == 100
assert search.value == 'takara' and box.checked and label.text == 'ready'
canvas.rect_filled((0, 0), (640, 240), 0xFF101418)
canvas.text((8, 20), 0xFFFFFFFF, 'Name', size=14, bold=True)
canvas.line((0, 24), (640, 24), 0xFF808080)
canvas.commit()
edit_seq = canvas.begin_edit(100, 30, 120, 20, '0x10')
assert edit_seq > 0 and canvas.take_edit() is None
gui.add_osd_message('hello', 1000)
gui.draw_text((10, 10), 0xFFFFFFFF, 'one frame only')
gui.set_clipboard('0x10400000')
for bad in (lambda: canvas.line((0, 0), (float('inf'), 0), 0xFFFFFFFF),
            lambda: canvas.rect((0, 0), (1, 1), 1 << 32),
            lambda: canvas.text((0, 0), 0xFFFFFFFF, 'x', size=0)):
    try:
        bad()
    except ValueError:
        pass
    else:
        raise AssertionError('invalid canvas primitive accepted')
while True:
    await event.frameadvance()
    click = canvas.take_click()
    if click is not None:
        label.set('clicked %d,%d wheel %.0f' % (click[0], click[1], canvas.take_wheel()))
    if button.clicked:
        search.value = 'pressed'
    if not box.checked:
        label.visible = False
    edit = canvas.take_edit()
    if edit is not None:
        label.set('edit %s %s %s' % (edit[0] == edit_seq, edit[1], edit[2]))
)PY");
	ExpectState(window, "running");
	{
		const auto windows = ScriptGui::Snapshot();
		assert(windows.size() == 1 && windows[0].title == "Inspector" && windows[0].canvas);
		assert(windows[0].canvasWidth == 640 && windows[0].children.size() == 5);
		assert(windows[0].edit.active && windows[0].edit.text == "0x10" && windows[0].edit.w == 120.0f);
		const auto& children = windows[0].children;
		assert(children[0].kind == ScriptGui::Kind::Checkbox && children[0].checked && children[0].group == "Filters");
		assert(children[2].kind == ScriptGui::Kind::Slider && children[2].value == 100.0f && children[2].max == 100.0f);
		assert(children[3].text == "takara" && children[4].text == "ready");
		uint64_t generation = 0;
		const auto primitives = ScriptGui::CanvasPrimitives(windows[0].id, generation);
		assert(generation == 1 && primitives->size() == 3);
		assert((*primitives)[1].type == ScriptGui::Primitive::Type::Text && (*primitives)[1].text == "Name");
		assert((*primitives)[1].bold && (*primitives)[1].textSize == 14.0f && (*primitives)[1].p[1] == 20.0f);
		assert(ScriptGui::ActiveOsdMessages().size() == 1);
		std::string clipboard;
		assert(ScriptGui::TakeClipboard(clipboard) && clipboard == "0x10400000" && !ScriptGui::TakeClipboard(clipboard));
		assert(Scripting::GetOverlay()->size() == 1); // the gui.draw_text call
		// The UI reports input; the script reads it on its next frame.
		ScriptGui::UiCanvasSize(windows[0].id, 800, 300);
		ScriptGui::UiCanvasClick(windows[0].id, 12.0f, 34.0f, false);
		ScriptGui::UiCanvasWheel(windows[0].id, 2.0f);
		ScriptGui::UiClicked(children[1].id);
		ScriptGui::UiSetChecked(children[0].id, false);
		Scripting::OnFrame();
		const auto after = ScriptGui::Snapshot()[0];
		assert(after.canvasWidth == 800 && after.children[4].text == "clicked 12,34 wheel 2");
		assert(after.children[3].text == "pressed" && after.children[3].scriptVersion > children[3].scriptVersion);
		assert(!after.children[4].visible && after.layoutVersion > windows[0].layoutVersion);
		assert(Scripting::GetOverlay()->empty()); // immediate drawing lasted one frame
		// Other scripts can't touch this script's widgets.
		assert(!ScriptGui::SetText(window + 1000, children[4].id, "stolen"));
		// Inline editor: the UI commits text; the script takes it on its next frame.
		ScriptGui::UiCanvasEditDone(windows[0].id, windows[0].edit.seq + 1, true, "ignored"); // stale seq
		ScriptGui::UiCanvasEditDone(windows[0].id, windows[0].edit.seq, true, "0x20");
		Scripting::OnFrame();
		const auto edited = ScriptGui::Snapshot()[0];
		assert(!edited.edit.active && edited.children[4].text == "edit True True 0x20");
	}
	Scripting::QueueStop(window);
	Scripting::OnFrame();
	ExpectState(window, "stopped");
	assert(ScriptGui::Snapshot().empty()); // a stopped script's windows close

	// World mesh: camera at z=500 looking down -Z; 60 degree fovy, 16:9 (same as the Python tests).
	const auto meshScript = Run("mesh.py", R"PY(
from array import array
from cemu import overlay, event
import math
f = 1 / math.tan(math.radians(30))
view = (1,0,0,0, 0,1,0,0, 0,0,1,-500)
proj = (f/(16/9),0,0,0, 0,f,0,0, 0,0,-1.00002,-2.00002, 0,0,-1,0)
# near triangle (z=0), far triangle (z=-1000), one behind the camera, one crossing the near plane
tris = array('f', [-10,-10,0, 10,-10,0, 0,10,0,
                   -10,-10,-1000, 10,-10,-1000, 0,10,-1000,
                   -10,-10,900, 10,-10,900, 0,10,900,
                   -10,0,0, 10,0,0, 0,0,1000])
overlay.mesh(0, tris, array('I', [0xFF00FF00, 0xFFFF0000, 0xFF0000FF, 0x80FFFFFF]))
overlay.mesh(5, array('f', [0,0,0, 100,0,0]), array('I', [0xFFFFFF00]), lines=True)
for bad in (lambda: overlay.mesh(16, tris, array('I', [1])),
            lambda: overlay.mesh(0, array('f', [1, 2]), array('I', [1])),
            lambda: overlay.mesh(0, tris, array('I', [1, 2])),
            lambda: overlay.mesh_camera(view[:11], proj)):
    try:
        bad()
    except ValueError:
        pass
    else:
        raise AssertionError('invalid mesh accepted')
overlay.mesh_camera(view, proj, fill_opacity=0.5)
while True:
    await event.frameadvance()
)PY");
	ExpectState(meshScript, "running");
	{
		const auto scene = Scripting::GetMeshScene();
		assert(scene->state.enabled && scene->groups[0] && scene->groups[5] && scene->groups[5]->lines);
		std::vector<MeshProjector::ScreenPrimitive> primitives;
		assert(MeshProjector::Project(*scene, {0, 0, 1280, 720}, {100, 100}, primitives));
		// behind-camera triangle dropped; near-plane crossing triangle clipped to a quad; plus the line
		assert(primitives.size() == 4);
		assert(primitives[0].depth > primitives[1].depth); // painter's order: far first
		assert(primitives[0].color == 0x80FF0000);        // far triangle, opacity 0.5
		const auto nearTriangle = std::find_if(primitives.begin(), primitives.end(),
			[](const auto& p) { return p.color == 0x8000FF00; });
		assert(nearTriangle != primitives.end() && nearTriangle->count == 3);
		assert(std::abs(nearTriangle->p[2].x - 640.0f) < 0.01f && nearTriangle->p[2].y < 360.0f); // +Y is up
		assert(std::count_if(primitives.begin(), primitives.end(), [](const auto& p) { return p.count == 4; }) == 1);
		assert(primitives.back().count == 2);             // lines after fills
		primitives.clear();
		MeshProjector::Project(*scene, {0, 0, 1280, 720}, {1, 100}, primitives);
		// budget 1: only the nearest fill survives (the clipped triangle reaching behind the eye) + the line
		assert(primitives.size() == 2 && primitives[0].color == 0x40FFFFFF && primitives[0].count == 4);
	}
	// A second script's mesh is its own scene: the first script's scene stays intact.
	const auto meshScript2 = Run("mesh2.py", R"PY(
from array import array
from cemu import overlay, event
overlay.mesh(7, array('f', [0,0,0, 0,50,0]), array('I', [0xFF00FFFF]), lines=True, on_top=True, thickness=3,
             opacity=0.5)
try:
    overlay.mesh(6, array('f', [0,0,0, 0,50,0]), array('I', [1]), lines=True, thickness=40)
except ValueError:
    pass
else:
    raise AssertionError('thick mesh accepted')
overlay.mesh_camera((1,0,0,0, 0,1,0,0, 0,0,1,-500), (1,0,0,0, 0,1,0,0, 0,0,-1.00002,-2.00002, 0,0,-1,0),
                    line_opacity=1.0)
while True:
    await event.frameadvance()
)PY");
	ExpectState(meshScript2, "running");
	{
		const auto scenes = Scripting::GetMeshScenes();
		assert(scenes->size() == 2);
		assert((*scenes)[0]->groups[0] && !(*scenes)[0]->groups[7]);
		assert(!(*scenes)[1]->groups[0] && (*scenes)[1]->groups[7] && (*scenes)[1]->groups[7]->onTop);
		std::vector<MeshProjector::ScreenPrimitive> merged;
		for (const auto& scene : *scenes)
			MeshProjector::Project(*scene, {0, 0, 1280, 720}, {100, 100}, merged);
		MeshProjector::SortMerged(merged);
		assert(merged.size() == 5 && merged.back().onTop && merged.back().count == 2);
		assert(merged.back().lineThickness == 3.0f && merged.back().color == 0x8000FFFF); // group overrides
		assert(merged.front().count != 2 && !merged.front().onTop); // fills first
	}
	Scripting::QueueStop(meshScript2);
	Scripting::OnFrame();
	assert(Scripting::GetMeshScenes()->size() == 1 && Scripting::GetMeshScene()->groups[0]);
	Scripting::QueueStop(meshScript);
	Scripting::OnFrame();
	assert(!Scripting::GetMeshScene()->state.enabled && !Scripting::GetMeshScene()->groups[0]);
	assert(Scripting::GetMeshScenes()->empty());
	// Occlusion: a wall at z=0 hides a line behind it (z=-300) but not one in front (z=200), nor a line
	// lying on the wall; with occlude off everything is drawn.
	const auto occludeScript = Run("occlude.py", R"PY(
from array import array
from cemu import overlay, event
import math
f = 1 / math.tan(math.radians(30))
view = (1,0,0,0, 0,1,0,0, 0,0,1,-500)
proj = (f/(16/9),0,0,0, 0,f,0,0, 0,0,-1.00002,-2.00002, 0,0,-1,0)
overlay.mesh_occluder(array('f', [-400,-400,0, 400,-400,0, 400,400,0,  -400,-400,0, 400,400,0, -400,400,0]))
overlay.mesh(5, array('f', [-50,0,-300, 50,0,-300,  -50,10,200, 50,10,200,  -50,-10,0, 50,-10,0]),
             array('I', [0xFFFF0000, 0xFF00FF00, 0xFF0000FF]), lines=True)
try:
    overlay.mesh_occluder(array('f', [1, 2, 3]))
except ValueError:
    pass
else:
    raise AssertionError('partial occluder accepted')
overlay.mesh_camera(view, proj, occlude=True, occluder_distance=0)
while True:
    await event.frameadvance()
)PY");
	ExpectState(occludeScript, "running");
	{
		const auto scene = Scripting::GetMeshScene();
		assert(scene->occluder && scene->occluder->positions.size() == 18 && scene->state.occlude);
		assert(scene->occluder->chunks.size() == 1 && scene->occluder->chunks[0].radius > 500.0f);
		std::vector<MeshProjector::ScreenPrimitive> primitives;
		MeshProjector::Project(*scene, {0, 0, 1280, 720}, {100, 100}, primitives);
		assert(primitives.size() == 2);
		assert(std::none_of(primitives.begin(), primitives.end(), [](const auto& p) { return p.color == 0xFFFF0000; }));
		auto open = *scene;
		open.state.occlude = false;
		primitives.clear();
		MeshProjector::Project(open, {0, 0, 1280, 720}, {100, 100}, primitives);
		assert(primitives.size() == 3);
		auto near = *scene;                 // the wall is 500 m away: past an occluder distance of 100 m it hides nothing
		near.state.occluderDistance = 100.0f;
		primitives.clear();
		MeshProjector::Project(near, {0, 0, 1280, 720}, {100, 100}, primitives);
		assert(primitives.size() == 3);
		near.state.occluderDistance = 600.0f;
		primitives.clear();
		MeshProjector::Project(near, {0, 0, 1280, 720}, {100, 100}, primitives);
		assert(primitives.size() == 2);
	}
	Scripting::QueueStop(occludeScript);
	Scripting::OnFrame();
	assert(Scripting::GetMeshScenes()->empty());
	// Occluder budget: 70,000 small far triangles come first, the wall last; nearest chunks are rasterized
	// first, so the wall still hides the line behind it.
	const auto budgetScript = Run("occluder_budget.py", R"PY(
from array import array
from cemu import overlay, event
import math
f = 1 / math.tan(math.radians(30))
view = (1,0,0,0, 0,1,0,0, 0,0,1,-500)
proj = (f/(16/9),0,0,0, 0,f,0,0, 0,0,-1.00002,-2.00002, 0,0,-1,0)
far = array('f', [0, 0, -2000, 1, 0, -2000, 0, 1, -2000]) * 70000
overlay.mesh_occluder(far + array('f', [-400,-400,0, 400,-400,0, 400,400,0,  -400,-400,0, 400,400,0, -400,400,0]))
overlay.mesh(5, array('f', [-50,0,-300, 50,0,-300,  -50,10,200, 50,10,200]), array('I', [0xFFFF0000, 0xFF00FF00]),
             lines=True)
overlay.mesh_camera(view, proj, occlude=True)
while True:
    await event.frameadvance()
)PY");
	ExpectState(budgetScript, "running");
	{
		const auto scene = Scripting::GetMeshScene();
		std::vector<MeshProjector::ScreenPrimitive> primitives;
		MeshProjector::Project(*scene, {0, 0, 1280, 720}, {100, 100}, primitives);
		assert(primitives.size() == 1 && primitives[0].color == 0xFF00FF00);
	}
	Scripting::QueueStop(budgetScript);
	Scripting::OnFrame();
	assert(Scripting::GetMeshScenes()->empty());
	// Frustum: chunks of 64 primitives (one per block below) in view, far left of the view, behind the
	// camera and 3000 m away; group 0 has a 2000 m draw distance, group 1 (the same) the camera's.
	{
		const float square[] = {0, 0, 0, 4, 0, 0, 0, 3, 12};
		const auto bounds = Scripting::ChunkBounds(square, 1, 3);
		assert(bounds.size() == 1 && bounds[0].x == 2.0f && bounds[0].y == 1.5f && bounds[0].z == 6.0f);
		assert(std::abs(bounds[0].radius - 6.5f) < 1e-4f);
		assert(Scripting::ChunkBounds(square, 0, 3).empty());
	}
	const auto frustumScript = Run("frustum.py", R"PY(
from array import array
from cemu import overlay, event
import math
f = 1 / math.tan(math.radians(30))
view = (1,0,0,0, 0,1,0,0, 0,0,1,-500)
proj = (f/(16/9),0,0,0, 0,f,0,0, 0,0,-1.00002,-2.00002, 0,0,-1,0)
tris = array('f')
for cx, cz in ((0, 0), (-5000, 0), (0, 900), (0, -3000)):
    for i in range(64):
        x = cx + (i % 8) * 3 - 12
        tris.extend((x, 0, cz, x + 2, 0, cz, x, 2, cz))
overlay.mesh(0, tris, array('I', [0xFF00FF00]), max_distance=2000)
overlay.mesh(1, tris, array('I', [0xFFFF0000]))
try:
    overlay.mesh(2, tris, array('I', [1]), max_distance=float('nan'))
except ValueError:
    pass
else:
    raise AssertionError('NaN draw distance accepted')
overlay.mesh_camera(view, proj)
while True:
    await event.frameadvance()
)PY");
	ExpectState(frustumScript, "running");
	{
		const auto scene = Scripting::GetMeshScene();
		assert(scene->groups[0]->chunks.size() == 4 && scene->groups[0]->maxDistance == 2000.0f);
		assert(scene->groups[1]->maxDistance == 0.0f && !scene->groups[2]);
		std::vector<MeshProjector::ScreenPrimitive> primitives;
		MeshProjector::Project(*scene, {0, 0, 1280, 720}, {1000, 1000}, primitives);
		const auto green = std::count_if(primitives.begin(), primitives.end(), [](const auto& p) { return p.color == 0xFF00FF00; });
		const auto red = std::count_if(primitives.begin(), primitives.end(), [](const auto& p) { return p.color == 0xFFFF0000; });
		assert(green == 64);  // only the chunk in view
		assert(red == 128);   // in view and the far one (no draw distance)
	}
	Scripting::QueueStop(frustumScript);
	Scripting::OnFrame();
	assert(Scripting::GetMeshScenes()->empty());

	// Code hooks: a fake backend stands in for Cemu's debugger breakpoints.
	{
		static std::vector<std::pair<uint32_t, bool>> s_backendCalls; // (address, installed)
		Scripting::CodeHookBackend backend;
		backend.install = [](uint32_t address, int64_t expected, std::string& error) {
			if (expected >= 0 && expected != 0x39800000)
			{
				error = "opcode mismatch";
				return false;
			}
			s_backendCalls.emplace_back(address, true);
			return true;
		};
		backend.remove = [](uint32_t address) { s_backendCalls.emplace_back(address, false); };
		Scripting::SetCodeHookBackend(backend);
		const auto hookScript = Run("hook.py", R"PY(
from cemu import memory, event
memory.write_u32(0x10000100, 7)
hook = memory.add_code_hook(0x0200E594, [(0x10000100, 4), (0x10000200, 2)], expected_opcode=0x39800000)
second = memory.add_code_hook(0x0200E594, [(0x10000104, 4)])        # shares the breakpoint
assert hook.read() == (0, 0, None)
for bad in (lambda: memory.add_code_hook(0x0200E596, [(0x10000100, 4)]),
            lambda: memory.add_code_hook(0x0200E598, [(0x10000100, 4)], expected_opcode=1),
            lambda: memory.add_code_hook(0x0200E59C, [])):
    try:
        bad()
    except (ValueError, RuntimeError):
        pass
    else:
        raise AssertionError('invalid code hook accepted')
second.remove()
await event.frameadvance()
hits, frame, data = hook.read()
assert hits == 1 and data == bytes([0, 0, 0, 7, 0xAB, 0xCD]), (hits, data)
while True:
    await event.frameadvance()
)PY");
		ExpectState(hookScript, "running");
		assert(s_backendCalls.size() == 1 && s_backendCalls[0] == std::make_pair(uint32_t{0x0200E594}, true));
		memory_base[0x10000200] = 0xAB;
		memory_base[0x10000201] = 0xCD;
		Scripting::OnCodeHook(0x0200E594);
		memory_base[0x10000103] = 9;   // changed after the hook: the snapshot keeps 7
		Scripting::OnFrame();
		ExpectState(hookScript, "running");
		Scripting::QueueStop(hookScript);
		Scripting::OnFrame();
		assert(s_backendCalls.size() == 2 && s_backendCalls[1] == std::make_pair(uint32_t{0x0200E594}, false));

		// Patch hooks: offsets added to the object in r4 when the instruction runs, never compounded.
		auto f32 = [](uint32_t address) {
			uint32_t bits = (uint32_t(memory_base[address]) << 24) | (uint32_t(memory_base[address + 1]) << 16) |
				(uint32_t(memory_base[address + 2]) << 8) | memory_base[address + 3];
			float value;
			std::memcpy(&value, &bits, 4);
			return value;
		};
		Scripting::SetPointer({320.0f, 180.0f, true, true, false});
		const auto patchScript = Run("patch.py", R"PY(
from cemu import memory, event, overlay
memory.write_f32(0x10000300, 10.0)
memory.write_f32(0x10000304, 20.0)
hook = memory.add_patch_hook(0x0200E240, 4)
hook.set(0x10000300, [(0, 5.0), (4, -1.0)])
x, y, inside, left, right = overlay.mouse()
assert (x, y, inside, left, right) == (320.0, 180.0, True, True, False), overlay.mouse()
overlay.capture_mouse(True)
await event.frameadvance()
hook.set(0x10000300, None)          # taken back out: the fields still hold what it wrote
try:
    hook.set(0x10000500, [(6, 0x1234, 2)])                  # 16-bit writes are absolute only
except ValueError:
    pass
else:
    raise AssertionError("a relative 16-bit patch was accepted")
hook.set(0x10000500, [(0, 7.5), (6, 0x1234, 2)], absolute=True)
while True:
    await event.frameadvance()
)PY");
		ExpectState(patchScript, "running");
		uint32_t gpr[32]{};
		gpr[4] = 0x10000300;
		Scripting::OnCodeHook(0x0200E240, gpr);
		assert(f32(0x10000300) == 15.0f && f32(0x10000304) == 19.0f);
		Scripting::OnCodeHook(0x0200E240, gpr);                    // unchanged since: not added again
		assert(f32(0x10000300) == 15.0f);
		gpr[4] = 0x10000400;                                       // another object: untouched
		Scripting::OnCodeHook(0x0200E240, gpr);
		Scripting::OnFrame();
		assert(f32(0x10000300) == 10.0f && f32(0x10000304) == 20.0f);
		// Absolute patches: written as given every time the instruction runs, 16-bit entries too.
		gpr[4] = 0x10000500;
		Scripting::OnCodeHook(0x0200E240, gpr);
		assert(f32(0x10000500) == 7.5f && memory_base[0x10000506] == 0x12 && memory_base[0x10000507] == 0x34);
		memory_base[0x10000500] = 0x42;                           // the game changes the fields
		memory_base[0x10000507] = 0x00;
		Scripting::OnCodeHook(0x0200E240, gpr);
		assert(f32(0x10000500) == 7.5f && memory_base[0x10000507] == 0x34);
		assert(Scripting::IsPointerCaptured());
		Scripting::QueueStop(patchScript);
		Scripting::OnFrame();
		assert(!Scripting::IsPointerCaptured());          // released when the script stops
		Scripting::SetCodeHookBackend({});
	}

	// Installing a hook makes Cemu drop its recompiled code, which can take longer than the 250 ms budget: that is
	// Cemu's time, not the script's (the watchdog must not fire during it, nor right after).
	{
		Scripting::CodeHookBackend backend;
		backend.install = [](uint32_t, int64_t, std::string&) {
			std::this_thread::sleep_for(std::chrono::milliseconds(400));
			return true;
		};
		backend.remove = [](uint32_t) { std::this_thread::sleep_for(std::chrono::milliseconds(300)); };
		Scripting::SetCodeHookBackend(backend);
		const auto slowHook = Run("slow_hook.py", R"PY(
from cemu import memory, event
hook = memory.add_code_hook(0x0200E594, [(0x10000100, 4)])
total = 0
for i in range(200000):                 # some Python after it, still inside the slice
    total += i
hook.remove()
while True:
    await event.frameadvance()
)PY");
		ExpectState(slowHook, "running");
		Scripting::OnFrame();
		ExpectState(slowHook, "running");
		Scripting::QueueStop(slowHook);
		Scripting::OnFrame();
		Scripting::SetCodeHookBackend({});
	}

	// Guest calls: queued by the script, run after the frame's scripts, results read on a later frame.
	{
		static std::vector<std::tuple<uint32_t, std::vector<uint32_t>, std::vector<double>>> s_calls;
		static std::vector<uint32_t> s_released;
		Scripting::GuestCallBackend backend;
		backend.call = [](uint32_t address, const uint32_t* gpr, size_t gprCount, const double* fpr, size_t fprCount,
			uint32_t& r3, double& f1, std::string& error) {
			s_calls.emplace_back(address, std::vector<uint32_t>(gpr, gpr + gprCount), std::vector<double>(fpr, fpr + fprCount));
			// The runtime lock is not held: starting and stopping scripts from here must not deadlock.
			Scripting::GetScripts();
			if (address == 0x02000100)
			{
				error = "the game said no";
				return false;
			}
			r3 = gprCount ? gpr[0] + 1 : 0;
			f1 = fprCount ? fpr[0] * 2 : 0.0;
			return true;
		};
		backend.opcode = [](uint32_t address) -> int64_t { return address < 0x02001000 ? 0x7C0802A6 : -1; };
		backend.allocate = [](uint32_t size) -> uint32_t { return size <= 0x100 ? 0x0e000100u : 0u; };   // Cemu's private heap, as in the app
		backend.release = [](uint32_t address) { s_released.push_back(address); };
		Scripting::SetGuestCallBackend(backend);
		const auto callScript = Run("call.py", R"PY(
from cemu import memory, event
a = memory.call(0x02000020, (5, 0xFFFFFFFF), (1.5,), expected_opcode=0x7C0802A6)
b = memory.call(0x02000100)
assert not a.done
for bad in (lambda: memory.call(0x02000022), lambda: memory.call(0x10000000), lambda: memory.call(0x02000020, expected_opcode=1),
            lambda: memory.call(0x02000020, range(9)), lambda: memory.call(0x02000020, (), (float('nan'),)),
            lambda: memory.scratch(0x1000), lambda: memory.scratch(0)):
    try:
        bad()
    except (ValueError, RuntimeError, MemoryError):
        pass
    else:
        raise AssertionError('invalid call accepted')
block = memory.scratch(0x40)
assert block == 0x0e000100 and memory.read_bytes(block, 4) == bytes(4)
memory.write_bytes(block, b'Item_Fruit_A')
assert memory.read_bytes(block, 12) == b'Item_Fruit_A'
await event.frameadvance()
assert a.done and a.result() == (6, 3.0), a.result()
assert b.done
try:
    b.result()
except RuntimeError as error:
    assert 'the game said no' in str(error)
else:
    raise AssertionError('failed call returned a result')
memory.call(0x02000020, (1,))          # still waiting when the script stops: dropped
while True:
    await event.frameadvance()
)PY");
		ExpectState(callScript, "running");
		assert(s_calls.size() == 2 && std::get<0>(s_calls[0]) == 0x02000020);
		assert((std::get<1>(s_calls[0]) == std::vector<uint32_t>{5, 0xFFFFFFFF}) && std::get<2>(s_calls[0]) == std::vector<double>{1.5});
		Scripting::OnFrame();
		ExpectState(callScript, "running");
		const size_t before = s_calls.size();
		Scripting::QueueStop(callScript);
		Scripting::OnFrame();
		ExpectState(callScript, "stopped");
		assert(s_released == std::vector<uint32_t>{0x0e000100});
		assert(!GuestMemory::Read(0x0e000100, data.data(), 1, error));   // private again once released
		Scripting::OnFrame();
		assert(s_calls.size() <= before + 1);
		Scripting::SetGuestCallBackend({});
	}

	// Folder-panel toggles: enabled scripts run, re-arm for the next game, and stop when disabled.
	const auto togglePath = s_temp / "toggle.py";
	std::ofstream(togglePath) << "from cemu import event\nwhile True:\n    await event.frameadvance()\n";
	Scripting::SetEnabled(togglePath, true);
	Scripting::SetEnabled(togglePath, true); // idempotent
	assert(Scripting::IsEnabled(s_temp / "." / "toggle.py") && Scripting::GetEnabled().size() == 1);
	const auto firstRun = Scripting::GetEnabled()[0].second;
	Scripting::OnFrame();
	ExpectState(firstRun, "running");
	Scripting::Restart(togglePath);
	const auto secondRun = Scripting::GetEnabled()[0].second;
	assert(secondRun != firstRun);
	Scripting::OnFrame();
	ExpectState(firstRun, "stopped");
	ExpectState(secondRun, "running");
	Scripting::RequestStopAll();
	Scripting::Shutdown(); // title closes: the toggle stays on and queues a new run
	const auto rearmed = Scripting::GetEnabled()[0].second;
	assert(rearmed != secondRun);
	ExpectState(secondRun, "stopped");
	ExpectState(rearmed, "queued");
	Scripting::OnFrame();
	ExpectState(rearmed, "running");
	Scripting::SetEnabled(togglePath, false);
	Scripting::OnFrame();
	ExpectState(rearmed, "stopped");
	assert(Scripting::GetEnabled().empty() && !Scripting::IsEnabled(togglePath));

	// The bundled WWHD scripts against the real cemu.gui/overlay API. Globals are zero,
	// as on a loading screen: each must start, open its window and keep running.
	if (const char* scripts = std::getenv("CEMU_TEST_SCRIPTS"))
	{
		const std::pair<const char*, const char*> bundled[] = {
			{"tww_inspector.py", "WWHD Inspector"},
			{"wwhd_actor_viewer.py", "WWHD Actor Viewer"},
			{"probes/camera_probe.py", "Camera probe"},
			{"collision_viewer.py", "TWW Collision Viewer"},
			{"wwhd_menu.py", nullptr},
		};
		std::vector<uint64_t> ids;
		for (const auto& [name, title] : bundled)
			ids.push_back(Scripting::QueueStart(std::filesystem::path(scripts) / name));
		for (int frame = 0; frame < 4; ++frame)
			Scripting::OnFrame();
		for (const auto id : ids)
			ExpectState(id, "running");
		const auto windows = ScriptGui::Snapshot();
		for (const auto& [name, title] : bundled)
		{
			if (!title)
				continue;
			const auto it = std::find_if(windows.begin(), windows.end(), [&](const auto& w) { return w.title == title; });
			assert(it != windows.end() && !it->children.empty());
			if (std::string(name) == "tww_inspector.py")
			{
				uint64_t generation = 0;
				assert(it->canvas && !ScriptGui::CanvasPrimitives(it->id, generation)->empty() && generation >= 2);
				ScriptGui::UiCanvasClick(it->id, 8 + 98 + 20, 15, false); // Actors tab
				Scripting::OnFrame();
				ScriptGui::UiCanvasClick(it->id, 8 + 5 * 98 + 20, 15, false); // Stage tab
				Scripting::OnFrame();
			}
		}
		assert(!Scripting::GetOverlay()->empty()); // probe/viewer/menu draw on the game view
		for (const auto id : ids)
		{
			ExpectState(id, "running");
			Scripting::QueueStop(id);
		}
		Scripting::OnFrame();
		assert(ScriptGui::Snapshot().empty() && Scripting::GetOverlay()->empty());
	}

	const auto cancelPath = s_temp / "cancel.py";
	std::ofstream(cancelPath) << "while True:\n    pass\n";
	const auto cancel = Scripting::QueueStart(cancelPath);
	std::thread cpu([] { Scripting::OnFrame(); });
	std::this_thread::sleep_for(std::chrono::milliseconds(10));
	Scripting::QueueStop(cancel);
	cpu.join();
	Scripting::OnFrame();
	ExpectState(cancel, "stopped");

	const auto pending = Scripting::QueueStart(s_temp / "pending.py");
	Scripting::RequestStopAll();
	Scripting::Shutdown();
	ExpectState(pending, "stopped");
	GuestMemory::SetTitleActive(false);
	assert(!GuestMemory::Read(0x10000000, data.data(), 1, error));
	assert(GuestMemory::GetRegions().empty());
	std::filesystem::remove_all(s_temp);
	munmap(memory_base, addressSpaceSize);
	std::cout << "Host scripting tests passed (synthetic MMU, no live game).\n";
}
