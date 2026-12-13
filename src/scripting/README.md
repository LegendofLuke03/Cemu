# Embedded Python runtime

This implementation follows the memory, frame-event, top-level `await`, and
controller API structure of the local Dolphin scripting fork. It is a separate
Wii U runtime: it does not import `dolphin`, reinterpret GameCube addresses, or
claim that Dolphin GUI, savestate, register, breakpoint, or 3D canvas APIs exist.

`ENABLE_PYTHON_SCRIPTING=ON` (the default) requires CPython 3.10 or newer with its
embedding development library. CMake discovers the interpreter and library
together and records that interpreter's `sys.base_prefix`. The application uses
an isolated `PyConfig`, without `PYTHONHOME`, `PYTHONPATH`, or user site packages.
The configured Python installation must remain present for this local build;
this is not a standalone bundled Python distribution. With the option disabled,
the memory viewer remains available and script starts report that Python is absent.

The selected script's parent and Cemu's installed `scripts` directory are on
`sys.path`. Each script has a distinct global dictionary and absolute `__file__`.
Imported Python modules are shared in one retained main interpreter. The
interpreter remains alive across title changes; script callbacks, coroutines,
and controller overrides are released at title shutdown.

## API

```python
from cemu import event, memory, controller, get_game_info

print(get_game_info())  # title_id, version, name, rpx_hash, base_rpx_hash, running

@event.on_frameadvance
def update():
    # Addresses are Wii U virtual addresses. Validate the exact game build first.
    print(event.get_frame_count())

@event.on_stop
def close():
    print("script stopped")

await event.frameadvance(2)
```

- `memory.read_bytes(address, size)` / `write_bytes(address, bytes)` transfer at
  most 16 MiB per call. Typed `read_` / `write_` functions support `u8`, `s8`,
  `u16`, `s16`, `u32`, `s32`, `u64`, `s64`, `f32`, and `f64`, all big endian.
  `read_float`/`write_float` and `read_double`/`write_double` are aliases.
- `memory.is_valid_address(address, size=1)` checks the complete mapped span
  (False for a number past the 32-bit space, such as a pointer read from freed
  memory plus an offset); `get_regions()` returns dictionaries with `address`,
  `size`, and `name`.
- `memory.read_many(addresses, size)` reads many spans in one call (`size`: one
  int for all, or one per address; at most 65536 addresses, 64 KiB each, 16 MiB
  in all) and returns `bytes` or `None` for each, None where unreadable.
  `memory.read_u32_many(addresses)` returns big-endian words, 0 where unreadable.
  Older builds lack both: check with `hasattr`.
- `overlay.mesh_stats()` -> (project ms, draw ms, primitives, frames drawn, frames that
  reused the projection): the render thread's cost of the meshes last frame.
- `cemu.fast` holds time-critical helpers written in C++ (`ScriptFast.cpp`);
  `fast.available()` says whether this build has them, and scripts keep a Python
  way. `shape_geometry(items, fill)`: items `(kind, 12-number 3x4 matrix, sizes)`
  with kind 0 sphere (radius), 1 box (low xyz, high xyz), 2 fan (radius, half
  angle, bottom, top), 3 cylinder fan (the same and the cylinder radius); returns
  `(line floats, [lines per item], triangle floats, [triangles per item])`, the
  floats as native-order float32 bytes for `array("f").frombytes`. Triangle index
  for segment tests: `tris_new(cell)`, `tris_set(index, id, float32 buffer)`,
  `tris_drop(index, id)`, `tris_count(index, id)`, `tris_hits(index, [(ax, ay,
  az, bx, by, bz), ...])` → `[bool]`. These need no frame callback.
  BotW readers over guest memory (`ScriptFastGuest.cpp`, frame callback only):
  `mesh_triangles(shape, columns, translation, materials)` (an
  hkpBvCompressedMeshShape: float32 triangles and uint32 material words, or None),
  `botw_actors(proc manager, matrix offset, hash path, {vtable: [paths]})` (the
  live actor list: `(address, x, y, z, vtable, name, hash or None, bodies)`),
  `havok_shape(shape, columns, translation, fill)` (lines, colours, triangles,
  `{kind: lines}`). Each mirrors the Python function named in its header.
  `read_string(address, length=256, encoding="utf-8")` reads a bounded NUL string.
- `memory.add_code_hook(address, ranges, expected_opcode=None)` (also
  `memory.CodeHook`) places a script breakpoint on a 4-byte aligned instruction.
  Each time the game executes it, the runtime copies `ranges` (a list of
  `(address, size)` pairs, at most 1 MiB in total; at most 64 hooks) and the game
  continues. `hook.read()` returns `(hits, frame, bytes_or_None)` with the latest
  copy, concatenated in range order; `hook.remove()` removes it. When
  `expected_opcode` is given, the hook is refused unless the original instruction
  matches, so a hook cannot patch the wrong title or revision. Hooks use the
  debugger's breakpoint mechanism (which works with the recompiler), share a
  breakpoint per address, and are removed when the script stops or the title
  closes. Copy only; the callback does not run Python on the CPU thread.
  Adding or removing a hook drops all recompiled code (a brief stutter): the recompiler
  copies code reached through tail jumps and inlined calls into other functions without
  tracking those ranges, so patching only the hooked address could leave a copy that
  never traps.
- `event.on_frameadvance` registers a zero-argument callback. It may be async.
  `event.set_frameadvance_callback(callback_or_None)` replaces the script's
  callbacks. `await event.frameadvance(n)` resumes after `n` subsequent swap
  boundaries and returns the runtime's frame number. `on_stop` / `on_unload`
  register synchronous cleanup callbacks.
- `controller.get_state(port=0)` returns `buttons`, `pressed`, `released`, and
  `left_x`, `left_y`, `right_x`, `right_y`. It reflects the most recent successful
  VPAD read, or a pending script override. `set_state(port=0, state=None, **fields)`
  accepts `buttons` and any stick axes (finite values in `[-1, 1]`). `BUTTONS`
  contains Wii U button masks. `get_physical_state(port=0)` returns the same fields for the device
  as read, before any script override (an override makes `get_state` return the override), so a
  script that holds the game's input neutral can still read the player's buttons.
  `get_pro_state(channel=0)` reads a Wii U Pro or Classic controller on WPAD channel 0-6 with the same
  fields and VPAD button masks (`BUTTONS`), or returns `None` when the channel has no such controller.
  `block_pro(True)` holds every Pro / Classic controller neutral for the game (its KPAD reads see no
  buttons or sticks) until `block_pro(False)` or the script stops; `get_pro_state` still reads them. `clear_state(port=0)` releases that script's
  override. Overrides persist until cleared or the owning script stops; the
  latest writer owns a port. Runtime stop/error/finish releases its overrides.
- `overlay` draws on a fixed 1280x720 canvas (`overlay.WIDTH`/`HEIGHT`) that Cemu
  stretches over the game image it presents in the main window, above the game and
  below Cemu's own ImGui windows. Each script keeps a retained command list: call
  `overlay.clear()` before redrawing, and its drawing disappears when it stops.
  Method names follow the Dolphin fork's HUD recorder: `line(a, b, color, thickness=1)`,
  `rect(a, b, color, rounding=0, thickness=1)`, `rect_filled(a, b, color, rounding=0)`,
  `circle(center, radius, color, thickness=1)`, `circle_filled(center, radius, color)`,
  `triangle(a, b, c, color, thickness=1)`, `triangle_filled(a, b, c, color)` and
  `text(pos, color, text, size=16, bold=False)` (bold draws the text double-struck over a
  dark outline). Points are `(x, y)` pairs; colors are `0xAARRGGBB`.
  At most 50,000 commands are kept across all scripts. With Cemu's Vulkan backend the
  renderer also stops before 60,000 vertices, so very large scenes are cut short there.
  Only the TV/main window is drawn, not the GamePad view.
- `overlay.load_image(width, height, rgba)` copies an RGBA8 image (any bytes-like object of exactly
  `width * height * 4` bytes, straight alpha, row 0 at the top, 1 to 2048 pixels per side) and returns
  its id. `overlay.image(id, a, b, uv0=(0, 0), uv1=(1, 1), color=0xFFFFFFFF)` draws the part `uv0`-`uv1`
  of it over the rectangle `a`-`b`, in order with the other overlay commands; `color` is an ARGB tint.
  Corners may be swapped to mirror the image, and texture coordinates outside 0-1 repeat the edge pixels.
  `overlay.free_image(id)` releases an image: retained commands that still name it draw nothing.
  A script holds at most 4096 images and 64 MiB of pixels (`RuntimeError` beyond). Ids are never reused,
  belong to the script that loaded them (`ValueError` for anyone else) and end with that run of the
  script, so a module shared between scripts must not keep them across runs. Feature-detect with
  `hasattr(overlay, "image")`.
  An image becomes a texture the first time it is drawn. At most 32 images or 4 MiB (or one larger image)
  are uploaded per rendered frame, and an image that is not uploaded yet is skipped, so a page of hundreds
  of new images fills in over a few frames. Only the copy happens in `load_image`; decoding in Python counts
  towards the script's time budget.
  Pixels are used like overlay colors, without any sRGB conversion: a pixel looks the same as a
  `rect_filled` of that color on every backend. Scaling is bilinear without mipmaps, so load images near
  the size they are drawn at, and give fully transparent pixels the color of their neighbours to avoid
  dark edges.
- `overlay.mesh(group, positions, colors, lines=False, on_top=False)` uploads a world
  mesh (groups 0-15; `array('f')` x,y,z and `array('I')` ARGB per triangle/line, per
  vertex or one colour) and `overlay.mesh_camera(view12, proj16, flip_y=, fill_opacity=,
  line_opacity=, max_distance=, line_thickness=, max_triangles=, enabled=)` sets the
  camera each frame. Cemu projects, near-clips, culls and depth-sorts the mesh in native
  code and draws the nearest `max_triangles` under the 2D overlay, as an X-ray layer
  (the game's depth buffer is not used). Upload only when a mesh changes.
  `overlay.clear_mesh()` removes it; it is also removed when the script stops. Each
  script has its own mesh scene (groups and camera), so several scripts can draw meshes
  at once; Cemu merges them in one painter's order (fills, lines, then on-top fills and
  lines, each far to near) and shares the vertex budget between them.
  `overlay.mesh_camera(..., background=0xAARRGGBB)` paints the game image under the mesh (a free
  camera's view no longer matches the game picture).
  `overlay.mesh_occluder(positions)` gives the scene depth-only triangles (array('f') x,y,z; never
  drawn; an empty array removes them). With `mesh_camera(..., occlude=True)` they are rasterized into
  a small software depth buffer each frame and every primitive that lies fully behind them (corners and
  centre) is dropped, e.g. collider outlines behind a wall. `mesh_camera(..., occluder_distance=)` uses only
  the occluder triangles within that distance in front of the camera (0 = the farthest group's draw distance). At most 25,000 occluder
  triangles are rasterized a frame, the nearest chunks first.
- `overlay.mouse()` returns `(x, y, inside, left_down, right_down)`: the pointer over the main
  window in overlay coordinates (1280x720 over the game image). `overlay.capture_mouse(True)`
  makes main-window clicks the script's (e.g. click-to-select) instead of GamePad touches for the
  game; released with `capture_mouse(False)` or when the script stops.
- `memory.add_patch_hook(address, register, expected_opcode=None)` arms a code hook that adds
  float offsets to the object held in `register` when the game executes `address`:
  `hook.set(object, [(offset, delta), ...])` starts or replaces an object's offsets and
  `hook.set(object, None)` takes them out. Fields still holding what the hook last wrote are not
  added to again, so offsets never compound, and every offset is reverted when the hook is
  removed or the script stops. (Used by the Collision Viewer's Collider Selector at cCcS::Set.)
  `hook.set(object, [(offset, value), ...], absolute=True)` writes the values as given every time the
  instruction runs instead (nothing is taken out afterwards); the menu's free camera uses it to place
  the game camera's eye / center / up just before d_camera builds its view.
  In absolute mode an entry `(offset, value, 2)` writes a 16-bit value (e.g. an s16 angle) instead,
  and offsets may be any 32-bit value: they wrap around the address space, so a hook keyed on a
  fixed pointer can write anywhere (`(target - object) & 0xFFFFFFFF`). Relative offsets stay
  limited to 0x10000.
  `overlay.mesh(..., thickness=, opacity=, max_distance=)` overrides the camera's line thickness,
  opacity and draw distance for one group (0 / negative = the camera's), e.g. collision wireframe and
  collider outlines with their own widths, drawn only up to a few hundred metres. Every upload is cut
  into chunks of 64 primitives with a bounding sphere; each frame a chunk wholly outside the camera's
  frustum (the projection's four sides, behind the eye, or past the group's draw distance) is skipped
  without transforming its vertices, and so are occluder chunks past every group's draw distance.
- `gui` follows the Dolphin fork's `dolphin.gui` (see its `python-stubs/dolphin/gui.pyi`).
  `gui.window(title)` opens a native Cemu window (one per title per script) with
  `button`, `checkbox`, `slider_float`, `text` and `input_text` widgets, each
  accepting `group=` (a titled box) and `text_color`/`bg_color`. Groups flow side by side
  and stack when the window is narrow: slider captions sit above their sliders, sliders and
  inputs are at least 140 px wide and text wraps at 240 px. Widget state reads
  back on the script's next frame: `button.clicked` (consumed when read),
  `checkbox.checked`, `slider.value`, `input.value`, `text.set()`, `.visible`.
  `window.canvas(w, h)` adds a freeform canvas above the widgets that grows with the
  window: draw with `line`, `rect`, `rect_filled`, `circle`, `circle_filled`,
  `triangle`, `triangle_filled` and `text(pos, color, text, size=13, font=None,
  bold=False)`, then `commit()`. Pending primitives persist until `clear()`.
  Text is placed at its **baseline**, as with Qt's `drawText`, so Dolphin row/column
  layouts line up unchanged. `canvas.width`/`height` follow the live size. Input:
  `mouse_pos()`, `take_click()`, `take_right_click()`, `take_wheel()`, `left_down()`,
  `right_down()` and `key_mask()` (W=1, A=2, S=4, D=8, Space=16, Shift=32, while the
  canvas has focus). Inline editing: `canvas.begin_edit(x, y, width, height,
  text="")` opens a text box over that canvas rectangle and returns its sequence
  number; Enter or losing focus commits, Escape cancels. `canvas.take_edit()`
  returns `(seq, committed, text)` once per finished edit (otherwise `None`);
  `canvas.cancel_edit()` closes it without a result. Only one editor is open per
  window; a new `begin_edit` replaces it. `gui.draw_*` draw on the game view for one frame (1280x720,
  so `gui.get_display_size()` returns that), `gui.add_osd_message()` shows a message
  at the bottom left of the game, and `gui.set_clipboard()` copies text.
  Not available: QSS `style=` (accepted and ignored), canvas images, hardware
  canvases/meshes (`NotImplementedError`), and in-viewport `gui.overlay()` panels
  (these open a normal window instead). A stopped script's windows close.
- Folder-panel toggles are also available to native code: `Scripting::SetEnabled`,
  `Restart`, `IsEnabled` and `GetEnabled`. Enabled scripts are re-queued when a
  title shuts down, so they start again with the next game.
- `get_game_info()` exposes Cemu's 32-bit RPX hash as `rpx_hash`; this is **not**
  SHA-256. `executable_hash` is `None`. Profile code must validate title/version,
  the Cemu hash, and/or known instruction signatures appropriately.

Frame callbacks execute synchronously from `GX2SwapScanBuffers` on its calling
emulated CPU thread. This counts guest swap submissions, not host screen refreshes
or necessarily every game simulation tick. Loading is queued until a running
title reaches that boundary; callbacks do not run on the registration frame.
Pausing emulation also pauses queued starts, single-script stops, and frame events.
The UI's Stop all action stops scripts immediately, including when paused.

Each callback/coroutine slice has a budget of 250 ms, enforced (with Stop) by a
watchdog thread that raises TimeoutError (or the stop) in the script at its next
bytecode. No line tracer runs: a trace function makes CPython 3.11 leave its
specialised fast paths and call into C on every line (scripts ran ~3.7x slower).
A failing script is stopped; other scripts continue. This is not a security
sandbox. Scripts are trusted local Python programs. Long blocking native
extension or I/O calls cannot be interrupted. Background-thread Cemu API calls are rejected; scripts
must perform emulator work on their frame callback/coroutine.

## Memory and lifecycle

All scripts share one interpreter, so modules a script imports from its folder (such as the
`ww` package) stay cached between runs. When a script starts and any cached module from its
folder has changed on disk, every cached module from that folder is dropped and imported
fresh; scripts already running keep the copies they imported.

The shared `GuestMemory` helper checks active-title state, 32-bit overflow,
complete mapped coverage (including region boundaries), and private Cemu/IOSU
ranges before copying any bytes. It rejects code-region writes because normal
raw writes would leave recompiled CPU code stale; use a graphic pack patch for
executable code. Data writes are supported.

`SetTitleActive(false)` takes the exclusive memory-access lock and must run before
MMU unmapping/reset. Reads take the shared lock; writes take the exclusive lock.
These locks protect the viewer/runtime against each other and title teardown.
They do not stop guest CPUs: a multi-field live read can observe guest changes
mid-snapshot. Pause emulation for stable memory inspection.

`RequestStopAll()` only flags cancellation and is safe before joining the PPC
scheduler. `Shutdown()` after the scheduler joins finishes Python cleanup and
resets the frame count/controller samples. It deliberately does not finalize
CPython from a different host thread. The retained main interpreter uses
`PyGILState_Ensure` on each dispatch rather than moving thread states between
threads.

## Host verification

```sh
python3 src/scripting/tests/run_host_tests.py --python-config python3-config
```

This builds the actual runtime and memory helper with a synthetic MMU and runs
native CPython tests for big-endian values, address holes/boundaries/overflow,
private/code protection, coroutine timing, callback cleanup, error isolation,
timeout/cancellation, controller press/release/ownership cleanup, overlay
publishing, validation, redraw and removal on stop, overlay images (copying, limits,
ownership, freeing while a drawing is held, a concurrent reader), `cemu.gui` windows, widgets,
canvas commits and input, OSD/clipboard, per-script ownership, folder toggles
(enable, restart, re-arm on title shutdown, disable), and the bundled WWHD scripts
loading against empty game globals. It does not
validate a live game, gameplay timing, Ghidra address mapping, or GUI rendering.
