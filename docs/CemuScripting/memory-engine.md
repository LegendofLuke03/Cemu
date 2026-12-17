# Memory Engine

Open **Tools → Memory viewer and watches…** in this Cemu build. The window is a native wxWidgets implementation of the memory browsing, typed fields, pointer watches, and search workflow in the local CemuMemoryEngine reference. It accesses Cemu's guest RAM directly and does not need the Windows executable, `pymem`, a process attachment, or a host RAM base address.

## Hex

One toolbar holds everything: the **address** box (Enter jumps there), **Go**, **◀ / ▶** (one page), the mapped-region drop-down, **Live**, and the typed value editor (**type**, **value**, **Read**, **Write**; Enter in the value box writes). The grid fills the window — resizing adds or removes rows — and the mouse wheel or trackpad scrolls three rows per notch. `??` means that address is not accessible; `00` bytes are dimmed.

Type or double-click on a byte to edit its two-digit hexadecimal value. Selecting a byte puts its address in the address box (so Read/Write act on it) and shows it read as u8, s8, u16, s16, u32, s32 and f32 in the status bar. Types include signed and unsigned 8/16/32/64-bit integers, float32, float64, strings, and raw bytes. Wii U values use big-endian byte order. Integers accept decimal or a `0x` prefix; raw bytes use space-separated hex. A string write includes the terminating NUL and permits at most 31 UTF-8 bytes. Reads display up to 32 string bytes, substituting dots for non-ASCII bytes. Raw-byte reads display 16 bytes; writes accept up to 256.

**Changes light up.** A byte that changes since the last read flashes **green** if it went up and **red** if it went down, at full strength for about a second, then fades out over the following refreshes; your own writes flash the same way. Scrolling keeps what is known about bytes still on screen, so moving through memory does not flash them.

**Live** re-reads the visible bytes every 100 ms, except while a byte editor is open. Each refresh is one guest-memory read for the whole page (per row, then per byte, only at unmapped edges), and only cells whose byte, validity or flash changed are touched, so a quiet page costs no grid redraw. Nothing is read while the window is minimized or hidden, and only the visible tab is refreshed. Pause emulation when a stable memory snapshot matters: reads are protected against title unload, but are not atomic against the game's CPU threads. Code ranges can be viewed; code writes are rejected because Cemu's compiled code cache would need invalidation. Data writes are checked against the entire mapped range, including address overflow, and emulator-private ranges are excluded.

## Watches and pointers

A watch has a description, an address expression, a type and a saved value, entered in the row under the list. **Add** creates one; select a row and use **Update** to save the fields into it. The list allows several selected rows: **Remove** (or Delete), **Write saved** and **Freeze** act on all of them. A live value that changes flashes green (number went up), red (went down) or amber (text or bytes changed). Only the watches on screen are read, every 100 ms while the Watches tab is shown. **Hex display** shows integers in hexadecimal.

- **Double-click** a watch to type a new live value; it is written at once.
- **Right-click** for: Edit live value, Pointer levels, View in hex, Freeze, Write saved value, Save live value (copies it into Saved), Copy address / chain, Copy resolved address, Copy live value, Remove.
- **Freeze** writes the saved value every 100 ms while the window exists (the Frozen column shows it), even when another tab is shown.
- **Points to** shows the address the expression resolves to.

The watch list is saved automatically in Cemu's user data folder (`memory_engine_watches.json`) and loaded the next time the window opens. Frozen watches come back unfrozen, so nothing is written to a game until you ask again.

### Multi-level pointers

Address expressions use hexadecimal numbers. A plain address such as `104782E4` reads that address directly. Each comma means "read the big-endian 32-bit pointer at the address so far, then add this offset":

```text
104782E4,6A14          -> read32(0x104782E4) + 0x6A14
104782E4,20,-10        -> read32(read32(0x104782E4) + 0x20) - 0x10
```

**Levels...** (next to the address field), or **Pointer levels...** in a watch's right-click menu, edits the chain as a base address plus one row per level. Each row shows the address its pointer is read from, the pointer value, and the address it gives. They update live, so a level that reads null or unmapped memory stands out. **Add level** / **Remove level** change the depth (up to 16). The final address and its value are shown underneath.

Every dereference is checked: null pointers, unmapped spans, arithmetic overflow and chains longer than 16 steps produce an error in the Live value column.

**Import...** accepts the CemuMemoryEngine list/folder format, including its `TWWHD.json`. Folders are flattened into description prefixes; pointer entries keep their subtype and extra offset. Imported addresses are source presets, not a claim that they match the running title/version. Recursive `pointer` subtypes are rejected as ambiguous; enter such a chain with Pointer levels instead. Imports append only when the whole file passes validation, never write memory, and are limited to 1,000 watches and a 2 MiB file.

**Export...** saves the native format (which can be imported again):

```json
{
  "version": 1,
  "watches": [
    {"label": "Example", "expression": "10000000", "type": "u32", "saved": "0"}
  ]
}
```

## Find

A first scan / next scan search in the style of Cheat Engine:

1. Choose the **type**, the **scan type**, a **value** (a second one for *Value between*), **Hex** (integers typed and shown in hex), **Align** (only addresses that are a multiple of it; it follows the type's size by default), and the **From** / **to** range (default `10000000`–`50000000`; unmapped parts are skipped). Then press **First scan**.
2. Narrow the results with **Next scan** as many times as needed. The type, alignment and range stay fixed until **Clear**.

| Scan type | First scan | Next scan | Strings / bytes |
|---|---|---|---|
| Exact value | yes | yes | yes (strings accept `*` wildcards after leading text) |
| Bigger than, Smaller than, Value between | yes | yes | — |
| Unknown initial value | yes | — | — |
| Increased by, Decreased by (integers wrap at the type's width) | — | yes | — |
| Increased, Decreased | — | yes | — |
| Changed, Unchanged | — | yes | yes |

Floats compare numerically after rounding the typed value to the type (so `0.1` finds a stored f32 0.1); NaN matches only Changed/Unchanged.

The results list shows each address, its **current** value (read live for the rows on screen), its **previous** value (from the last scan) and its region. Double-click a result to open it in the hex view; right-click it, or use **Add selected to watches** / **Add all listed**, to add watches.

Scans run in slices of about 25 ms on a timer, so the window stays responsive; **Cancel** stops one:
- A cancelled first scan keeps the matches found so far.
- A cancelled next scan keeps the previous results, except that an unknown-value snapshot keeps the blocks it already compared.

Limits:
- A list holds up to 4,000,000 results.
- *Unknown initial value* copies the whole range, at most 512 MiB. Its results stay a compact snapshot (only the first 1,000 are listed) until a next scan leaves 4,000,000 or fewer.

Searches sample live RAM over time unless emulation is paused.

## Verification

The conversion and expression tests are independent of wxWidgets and guest RAM:

```sh
clang++ -std=c++20 -Wall -Wextra -pedantic \
  src/gui/wxgui/tests/MemoryEngineValueTest.cpp \
  -o /tmp/cemu_memory_value_test
/tmp/cemu_memory_value_test
```

They cover signed boundaries, big-endian integers and floating-point values, string/byte encoding, pointer-chain syntax and level-by-level walks, null pointers, arithmetic overflow, the change-flash rules (direction, fading), and the scan rules (typed comparisons, hex input, wrap-around, f32 rounding, string wildcards, aligned matches). A full Cemu build checks wxWidgets integration; interaction with a running title is a separate validation step.

## Reference provenance

Feature and file-format reference: `CemuMemoryEngine.py`, `README.md`, and `TWWHD.json` in the user's local CemuMemoryEngine checkout. This implementation was written independently in C++; no source from that checkout was copied, and the original files are unchanged. Guest-memory checks are shared with Cemu's new Python scripting bridge through `src/scripting/GuestMemory.h`.
