# `IsPlayed_DemoXXX_X` GameData Executable Paths & Checks (`U-King.rpx`)

This document catalogs every executable path, flag handle, and check on `IsPlayed_DemoXXX_X` GameData flags in **The Legend of Zelda: Breath of the Wild** (Wii U `U-King.rpx`), cross-referenced with the Switch decompilation (`tools/botw-master (switchdecomp)`) and decoded game data (`decode/demo_names.json`).

---

## 1. Architecture & Access Mechanisms

In `U-King.rpx`, `IsPlayed_DemoXXX_X` boolean flags are accessed through `GameDataMgr__sInstance` via three mechanisms:

1. **Direct String Lookup (`GameDataMgr`)**:
   - `FUN_0320fa14(buffer, outBool, &flagName, debugFlag)`: Hashes `flagName` (`FUN_0320f45c`) and reads the boolean (`FUN_0320f994` -> `FUN_03234a64`).
   - `FUN_0320fa78(buffer, outBool, &flagName, debugFlag)`: Same lookup, calling `FUN_0320f9a4` -> `FUN_03234a64`.
   - `FUN_02e1cc84(flagNamePtr, bufferSelect)`: Convenience wrapper; if `bufferSelect == 0`, reads `**(GameDataMgr__sInstance + 0x710)` (save/reset buffer); otherwise reads `**(GameDataMgr__sInstance + 0x700)` (active buffer).
   - `FUN_032002d4(..., GameDataMgr__sInstance, value, &flagName)`: Sets a boolean flag by name.

2. **Pre-resolved `gdtCommonFlags` Handles (`FlagHandle` table)**:
   - `FUN_02de6bf4` initializes **66** `IsPlayed_DemoXXX_X` `FlagHandle` globals at **`0x1046642c`–`0x10466530`** (4 bytes each) using string-returning thunks at `0x02e20d50`+ (backed by strings at `0x102012a8`–`0x102017bc`).
   - Active C++ getters/setters in `0x02e194e4`–`0x02e19604` wrap `FUN_02e141cc(handle, debug)` (`getBool`) and `FUN_02e142dc(..., value, handle, debug)` (`setBool`). Flags without a `0x02e19xxx` wrapper are only referenced by EventFlows, AI/Query nodes, or data files.

3. **Dynamic Format Strings**:
   - `"IsPlayed_Demo%03d_0"` (`0x1022bf84`) in `FUN_02f3e100` (Captured Memories `Demo126_0`–`Demo137_0`).
   - `"%s%3d_%1d"` with `"IsPlayed_Demo"` (`0x10224320` -> `DAT_1052e854`) in `FUN_02f0d758` (Adventure Log / Memory Replay UI).

---

## 2. Direct & Wrapper Executable Paths by Subsystem

### 2.1 World & Time (`world::TimeMgr`)
| Flag | `U-King.rpx` Address | Function / System | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo103_0` | `0x03660e8c` (`0x103019e8`) | `world::TimeMgr::loadFlags` (`worldTimeMgr.cpp`) | Resolves `FlagHandle` into `param_1 + 0xc8` (`mIsPlayedDemo103Flag`). Time of day is held at `DefaultTime` until `IsPlayed_Demo103_0` (or `Demo997_0`) becomes true. |

### 2.2 Scope & Sheikah Slate Tutorials (`Demo010_1`, `Demo042_1`)
| Flag | `U-King.rpx` Address | Function / Caller | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo010_1` | `0x02e194e4` (`DAT_10466430`) | `FUN_02a2e118` (`0x02a2e610`) | Scope controller: checks `FUN_02e194e4(0) == 0` (along with other state flags) before triggering `Demo010_0` ("Using the scope for the first time"). |
| `IsPlayed_Demo010_1` | `0x02e194e4` (`DAT_10466430`) | `FUN_02d164e8` (`0x02d19ca4`) | Player state: checks `FUN_02e194e4(0) == 0` alongside `FUN_02e193f4(0) == 0` before dispatching `0x101e0c50`. |
| `IsPlayed_Demo042_1` | `0x02e194f4` (`DAT_10466438`) | `FUN_03054e4c` (`0x03054e78`) | Slate/Rune UI check: requires `FUN_02e194f4(0) == 0` ("Slate menu - First time close") along with `FUN_02e19414(0) != 0` and `FUN_02e193f4(0) == 0` to return `1`. |

### 2.3 SaveMgr & AutoSave (`Demo109_1`)
| Flag | `U-King.rpx` Address | Function / Caller | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo109_1` (get) | `0x02e19504` (`DAT_10466440`) | `FUN_02e3bf20` (`0x02e3bf40`) | Save eligibility helper: requires `IsPlayed_Demo109_1 != 0` and `FUN_02e1c034() == 0` (and scene/prohibition checks) to allow saving (returns `false` when allowed, `true` when blocked). |
| `IsPlayed_Demo109_1` (get/set) | `0x02e19504` / `0x02e19514` | `FUN_02e3c600` (`0x02e3c698`, `0x02e3c6ac`) | If `FUN_02e3bf20` blocks save and `IsPlayed_Demo109_1 == 0`, sets `IsPlayed_Demo109_1 = 1` and aborts save. |
| `IsPlayed_Demo109_1` (get) | `0x02e19504` | `FUN_02e3eddc` (`0x02e3eef0`) | AutoSave trigger: if `FUN_02e3bf20` blocks and `IsPlayed_Demo109_1 == 0`, marks `param_3 + 0x1964 = 1` and `0x1961 = 1`. |
| `IsPlayed_Demo109_1` (get/set) | `0x02e19504` / `0x02e19514` | `FUN_02e3f5a0` (`0x02e3f5f0`, `0x02e3f604`) | Save execution: if `FUN_02e3bf20` blocks and `IsPlayed_Demo109_1 == 0`, sets `IsPlayed_Demo109_1 = 1` and aborts. |
| `IsPlayed_Demo109_1` (get/set) | `0x02e19504` / `0x02e19514` | `FUN_02e41950` (`0x02e41ac0`, `0x02e41af0`, `0x02e41b04`) | SaveMgr state transition: checks `FUN_02e19504(0)` and if `0`, sets `IsPlayed_Demo109_1 = 1`. |

### 2.4 Player / Master Sword (`Demo112_0`)
| Flag | `U-King.rpx` Address | Function / Caller | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo112_0` | `0x02e19524` (`DAT_10466444`) | `FUN_02d6bc2c` (`0x02d6c3b8`) | In `switch(uVar4)` case `0x1800022`: if `IsPlayed_Demo112_0 != 0`, `Weapon_Sword_070` is absent, and `FUN_02e142cc(0) == 0`, sets `*(param_9 + 0x16dc) = 0x1d`. |

### 2.5 Divine Beasts & PauseMenuDataMgr (`Demo116_0`, `Demo119_0`, `Demo122_0`, `Demo125_0`, `Demo126_0`)
| Flag | `U-King.rpx` Address | Function / Caller | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo116_0` | `0x02e19534` (`DAT_10466448`) | `FUN_0286b598` (`0x0286b5bc`, `0x0286b610`) | Checks `IsPlayed_Demo116_0` ("Vah Rudania move") to determine state (`0..3`) alongside `FUN_02e1af4c` and `FUN_02e1ae9c`. |
| `IsPlayed_Demo122_0` (set) | `0x02e19554` (`DAT_10466450`) | `FUN_02eb4518` (`0x02eb4c9c`) | `PauseMenuDataMgr`: when `Clear_RemainsWater` is set and `Obj_HeroSoul_Zora` is missing, grants the ability and sets `IsPlayed_Demo122_0 = 1`. |
| `IsPlayed_Demo119_0` (set) | `0x02e19544` (`DAT_1046644c`) | `FUN_02eb4518` (`0x02eb4d1c`) | `PauseMenuDataMgr`: when `Clear_RemainsWind` is set and `Obj_HeroSoul_Rito` is missing, grants the ability and sets `IsPlayed_Demo119_0 = 1`. |
| `IsPlayed_Demo125_0` (set) | `0x02e19564` (`DAT_10466454`) | `FUN_02eb4518` (`0x02eb4d9c`) | `PauseMenuDataMgr`: when `Clear_RemainsElectric` is set and `Obj_HeroSoul_Gerudo` is missing, grants the ability and sets `IsPlayed_Demo125_0 = 1`. |
| `IsPlayed_Demo126_0` (set) | `0x02e19574` (`DAT_10466458`) | `FUN_02eb4518` (`0x02eb4e1c`) | `PauseMenuDataMgr`: when `Clear_RemainsFire` is set and `Obj_HeroSoul_Goron` is missing, Wii U `U-King.rpx` calls `FUN_02e19574` (`IsPlayed_Demo126_0 = 1`) instead of `IsPlayed_Demo116_0` (fixed to `setFlag_IsPlayed_Demo116_0(true)` in Switch `uiPauseMenuDataMgr.cpp:480`). |

### 2.6 Hyrule Castle Bosses & Calamity / Dark Beast Ganon (`Demo141_X`, `Demo142_0`, `Demo145_0`, `Demo146_0`, `Demo147_0`)
| Flag / Param | `U-King.rpx` Address | Function / Caller | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `"IsPlayed_DemoFlagName"` | `0x028c65a8` (`0x101581ec`) | `ai::SiteBossRoot::loadParams` | Loads static AI parameter `"IsPlayed_DemoFlagName"` into `param_1 + 0x18` (`mIsPlayed_DemoFlagName_s`). Called by `FUN_028b1154`, `FUN_028bc3bc`, `FUN_028d766c`, `0x028e3728`. |
| `IsPlayed_Demo141_1`, `141_2`, `141_3`, `142_0` | `0x02e19584`–`0x02e195b4` | `FUN_027273b8` (`0x027274d4`–`0x02727558`) | Checks the corresponding flag based on boss index `iVar6`: `0/4/8` -> `Demo141_1`; `1/5/9` -> `Demo141_2`; `2/6/10` -> `Demo141_3`; `3/7/11` -> `Demo142_0`; ANDs result into `bVar1`. |
| `IsPlayed_Demo145_0` | `0x1054b020` (init `FUN_030fd78c`) | `FUN_030f58e0`, `FUN_030f7450`, `FUN_030fa1e8` | Checks `IsPlayed_Demo145_0` (`GameDataMgr + 0x700`) alongside `FirstInHyruleCastleBossRoom`; if `IsPlayed_Demo145_0 != 0` and `FirstInHyruleCastleBossRoom == 0`, sets `FirstInHyruleCastleBossRoom = 1`. |
| `IsPlayed_Demo147_0` | `0x1054afec` (init `FUN_030fd78c`) | `FUN_030fa1e8` (`0x030fb388`) | Checks `IsPlayed_Demo147_0` (`GameDataMgr + 0x700`); if true, checks actor/object name against `"Grudge"`. |
| `IsPlayed_Demo147_0` | `0x02e195c4` (`DAT_104664c0`) | `FUN_02a43e9c`, `FUN_02a4c734`, `FUN_02c30268` | Requires `IsPlayed_Demo147_0 == 0` (alongside `MainField` / AoC2 / `FUN_02e19434`) to allow DLC/scene-start demo triggers (`Demo200_0`, `Demo201_0`, `Demo600_0`, `Demo600_1`, `Demo025_0`). |
| `IsPlayed_Demo146_0` | `0x02ecad00` (`0x1021c3e0`) | `FUN_02ecad00` | Checks `IsPlayed_Demo146_0` via `FUN_02e1cc84(&local_10, 0)` and invokes vtable `+0xd4` (if played) or `+0xcc` (if not) on `*(param_1 + 0xb4)`. |
| `IsPlayed_Demo146_0` | `0x03312e1c` (`0x102ae710`) | `FUN_03312e1c` | Checks `IsPlayed_Demo146_0` (`GameDataMgr + 0x710`); if true, attaches `HorseReinsName` and `HorseSaddleName` parameters for Dark Beast Ganon horse spawning. |

### 2.7 Amiibo & Spawn Prohibitions (`Demo146_0`, `Demo142_0`, `Demo141_0..3`)
Three functions check the exact same 6-flag sequence (`IsPlayed_Demo146_0`, `IsPlayed_Demo142_0`, `IsPlayed_Demo141_0`, `IsPlayed_Demo141_1`, `IsPlayed_Demo141_2`, `IsPlayed_Demo141_3`) plus `NakedIsland_ProhibitAmiibo` against `**(GameDataMgr__sInstance + 0x710)`:
- **`FUN_029e5ebc`** (`0x10184a24`–`0x10184a88`): Called by `FUN_029e68ac`, `FUN_02a2d0b0`, `FUN_02d12fc0`. Returns `0` if any of the 7 flags is true; otherwise returns `*(param_1 + 200) >> 6 & 1`.
- **`FUN_029e7308`** (`0x10184b00`–`0x10184b64`): Called by `FUN_02d12fc0`. Returns `1` if `Demo146_0` or `NakedIsland_ProhibitAmiibo` is true; returns `0` if `Demo142_0` or `Demo141_0..3` is true; otherwise returns `*(param_1 + 200) >> 6 & 1`.
- **`FUN_0331b230`** (`0x102aed94`–`0x102aedf8`): Checks `IsGet_PlayerStole2 == 1`, `IsInHyruleCastleArea == 0`, all 6 `IsPlayed_Demo146/142/141` flags `== 0`, and `NakedIsland_ProhibitAmiibo == 0` before returning `1`.

### 2.8 Dragons (`Demo480_1`, `Demo480_3`)
| Flag | `U-King.rpx` Address | Function | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo480_1` | `0x0200c690` (`0x10003138`) | `FUN_0200c690` (`0x0200db94`) | When `param_6[0x5b7] == 3` (dragon encounter match), reads `IsPlayed_Demo480_1` (`GameDataMgr + 0x710`); if true, sets `param_6[0x601] |= 0x80000`. |
| `IsPlayed_Demo480_3` | `0x02575af0` (`0x100e3918`) | `FUN_02575af0` (`0x02575c2c`) | When player distance squared `< DAT_100e38b8`, reads `IsPlayed_Demo480_3` (`GameDataMgr + 0x710`) to gate `param_9 + 0x2e` bit `0x20` (Naydra's Scale first drop). |

### 2.9 Divine Beast Explanations & Ganon Phase (`Demo705_0`, `706_0`, `708_0`, `709_0`, `717_0`, `721_0`)
| Flag | `U-King.rpx` Address | Function / Caller | Check / Behavior |
| :--- | :--- | :--- | :--- |
| `IsPlayed_Demo705_0`, `706_0`, `708_0`, `717_0` | `0x02e195d4`–`0x02e19604` | `FUN_02da6048` (`0x02da60b0`–`0x02da60f8`) | Reads flag based on `piVar2[0x1a]`: `0` -> `Demo705_0`, `1` -> `Demo706_0`, `2` -> `Demo708_0`, `3` -> `Demo717_0`. |
| `IsPlayed_Demo709_0` | `0x023759f8` (`0x10092a34`) | `FUN_023759f8` (`0x02375b08`) | Reads `IsPlayed_Demo709_0` (`GameDataMgr + 0x700` via `FUN_0320fa78`); if `0`, triggers `Demo709_0` ("Vah Naboris - Showing the attack point demo"). |
| `IsPlayed_Demo721_0` | `0x023748a4` (`0x10092880`) | `FUN_023748a4` (`0x023749cc`) | Reads `IsPlayed_Demo721_0` (`GameDataMgr + 0x700` via `FUN_0320fa78`); if `0`, triggers `Demo721_0` / `"Electlic_Attack"` ("Vah Naboris's Attack demo"). |

### 2.10 `IsPlayed_Demo164_0` & `FirstTower` Quest Step Dependency (`FirstTower_Activated` / `FirstTower_Finish`)
`IsPlayed_Demo164_0` is not hardcoded as a string literal in `U-King.rpx`; instead, it is set by EventFlow (`Demo004_0.json` `Event324`: `EventSystemActor.Demo_FlagON`) and evaluated dynamically by `QuestMgr` (`ksys::qst::Quest`) from `Quest/QuestProduct.bquestpack` (`tools/botw-re-notes/game_files/QuestProduct.questpack` lines 1–21):
- **Quest Definition (`FirstTower`)**:
  - `Steps[0]` (`Ready`): `NextFlag: FirstTower_Activated` (loaded into `step + 0x34` by `FUN_034e9840`).
  - `Steps[1]` (`Finish`): `NextFlag: FirstTower_Finish` (`step + 0x34`), paired via `StepDependencyFlags` (`FUN_034e4a3c` / `FUN_034e9840`) with `DependencyFlag: IsPlayed_Demo164_0` (`bool`, stored in `step + 0x18`, type `0` in `step + 0x20`).
- **Executable Evaluation (`FUN_034e5e88` -> `FUN_034ea474`)**:
  1. `FUN_034e5e88` first evaluates `Steps[0]` (`Ready`) via `FUN_034ea474` -> `FUN_034ea204`, setting `cVar1 = *(char *)(Steps[0] + 0x25)` to `1` **only if `FirstTower_Activated` is set** (since `Steps[0]` has no `DependencyFlag`, `FUN_034ea29c` returns `0`).
  2. It then loops backwards over `uVar9 = mSteps.size() - 1` down to `0` with the guard `if ((cVar1 != '\0') || (uVar9 == 0))`.
  3. **If `FirstTower_Activated` is set (`cVar1 == 1`)**: `FUN_034ea474` evaluates `Steps[1]` (`Finish`). If `FirstTower_Finish` is `0`, `FUN_034ea29c` checks `IsPlayed_Demo164_0` (`step + 0x18`); when `IsPlayed_Demo164_0` is `1`, `FUN_034e8d5c` **sets `FirstTower_Finish = 1`**.
  4. **If `FirstTower_Activated` is NOT set (`cVar1 == 0`)**: `Steps[1]` is **skipped entirely** by `if ((cVar1 != '\0') || (uVar9 == 0))`. Setting `IsPlayed_Demo164_0` alone neither triggers `FirstTower_Activated` nor sets `FirstTower_Finish`.

---

## 3. Dynamic Format-String Paths

### 3.1 Captured Memories (`"IsPlayed_Demo%03d_0"`)
- **Format String**: `0x1022bf84` (`"IsPlayed_Demo%03d_0"`).
- **Index Table**: `0x1022bf54`–`0x1022bf80` (12 integers: `126`–`137`, i.e., `Demo126_0`–`Demo137_0`), indexed by `FUN_02f3e08c(index)` (clamped to `0..11`).
- **Checker**: `FUN_02f3e100` formats the flag name and calls `FUN_02e1cc84(buf, 0)`.
- **Callers**: `FUN_02f3e144` (`0x02f3e240`), `FUN_02f3f000` (`0x02f3f024`), `FUN_02f3f228` (`0x02f3f2ac`).

### 3.2 Adventure Log / Memory Replay UI (`"%s%3d_%1d"`)
- **Prefix String**: `0x10224320` (`"IsPlayed_Demo"`), stored into `DAT_1052e854` by `FUN_02f143d0` (alongside `LayoutMsg/PauseMenu_00` and `T_DemoCaption_00`).
- **Formatter**: `FUN_02f0d758` formats `"%s%3d_%1d"` from two tables (`DAT_102239b8` and `DAT_1022385a`, stride `0x46`, e.g., `660_0` `ValleyVillage`, `661_0` `DeathMountain_Entrance`).
- **Checker**: `FUN_02f0d8f4` (for `param_10 < 0x17`) checks `0 < demoId` and `FUN_02e1cc84(&buf, 0)`.
- **Callers**: `FUN_02f0d9d4`, `FUN_02f0dc68`, `FUN_02f0e350`, `FUN_02f0eb5c`, `FUN_02f0f2a8`, `FUN_02f0f43c`, `FUN_02f0f6c8`.

---

## 4. Complete `gdtCommonFlags` Table (`0x102012a8`–`0x102017bc`)

All 66 flags below are registered in `FUN_02de6bf4` into `FlagHandle` globals `0x1046642c`–`0x10466530` (4-byte stride). Flags without a listed C++ wrapper are only queried/set via EventFlows, AAMP, or AI/Query nodes.

| Index | Flag Name | String Addr | `FlagHandle` Addr | C++ Wrapper (`get`/`set`) |
| :---: | :--- | :---: | :---: | :--- |
| 0 | `IsPlayed_Demo010_0` | `0x102012a8` | `0x1046642c` | — |
| 1 | `IsPlayed_Demo010_1` | `0x102012bc` | `0x10466430` | `FUN_02e194e4` (get) |
| 2 | `IsPlayed_Demo042_0` | `0x102012d0` | `0x10466434` | — |
| 3 | `IsPlayed_Demo042_1` | `0x102012e4` | `0x10466438` | `FUN_02e194f4` (get) |
| 4 | `IsPlayed_Demo102_0` | `0x102012f8` | `0x1046643c` | — |
| 5 | `IsPlayed_Demo109_1` | `0x1020130c` | `0x10466440` | `FUN_02e19504` (get), `FUN_02e19514` (set) |
| 6 | `IsPlayed_Demo112_0` | `0x10201320` | `0x10466444` | `FUN_02e19524` (get) |
| 7 | `IsPlayed_Demo116_0` | `0x10201334` | `0x10466448` | `FUN_02e19534` (get) |
| 8 | `IsPlayed_Demo119_0` | `0x10201348` | `0x1046644c` | `FUN_02e19544` (set) |
| 9 | `IsPlayed_Demo122_0` | `0x1020135c` | `0x10466450` | `FUN_02e19554` (set) |
| 10 | `IsPlayed_Demo125_0` | `0x10201370` | `0x10466454` | `FUN_02e19564` (set) |
| 11 | `IsPlayed_Demo126_0` | `0x10201384` | `0x10466458` | `FUN_02e19574` (set) |
| 12–25 | `IsPlayed_Demo127_0` .. `IsPlayed_Demo141_0` | `0x10201398`–`0x1020149c` | `0x1046645c`–`0x10466490` | — (`Demo127_0`–`139_0`, `141_0`) |
| 26 | `IsPlayed_Demo141_1` | `0x102014b0` | `0x10466494` | `FUN_02e19584` (get) |
| 27 | `IsPlayed_Demo141_2` | `0x102014c4` | `0x10466498` | `FUN_02e19594` (get) |
| 28 | `IsPlayed_Demo141_3` | `0x102014d8` | `0x1046649c` | `FUN_02e195a4` (get) |
| 29 | `IsPlayed_Demo142_0` | `0x102014ec` | `0x104664a0` | `FUN_02e195b4` (get) |
| 30–36 | `IsPlayed_Demo143_0` .. `IsPlayed_Demo146_0` | `0x10201500`–`0x10201578` | `0x104664a4`–`0x104664bc` | — (`Demo143_0`–`4`, `145_0`, `146_0`) |
| 37 | `IsPlayed_Demo147_0` | `0x1020158c` | `0x104664c0` | `FUN_02e195c4` (get) |
| 38–60 | `IsPlayed_Demo148_0` .. `IsPlayed_Demo704_0` | `0x102015a0`–`0x10201758` | `0x104664c4`–`0x1046651c` | — (`148_0`–`162_0`, `380_0`, `480_1/3`, `610_0..3`, `660_0..664_0`, `670_1`, `704_0`) |
| 61 | `IsPlayed_Demo705_0` | `0x1020176c` | `0x10466520` | `FUN_02e195d4` (get) |
| 62 | `IsPlayed_Demo706_0` | `0x10201780` | `0x10466524` | `FUN_02e195e4` (get) |
| 63 | `IsPlayed_Demo708_0` | `0x10201794` | `0x10466528` | `FUN_02e195f4` (get) |
| 64 | `IsPlayed_Demo717_0` | `0x102017a8` | `0x1046652c` | `FUN_02e19604` (get) |
| 65 | `IsPlayed_Demo718_0` | `0x102017bc` | `0x10466530` | — |
