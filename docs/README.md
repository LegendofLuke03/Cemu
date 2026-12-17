# Docs

| Folder | What is in it |
|---|---|
| [BotW/](BotW/) | Breath of the Wild (Wii U, USA v208): the three overview documents and the research behind them |
| [BotW/Glitches/](BotW/Glitches/) | One write-up per glitch: cause, recorded runs, offsets |
| [BotW/Systems/](BotW/Systems/) | Game systems the glitches stand on: Link's physics body, speed limits, the `IsPlayed_Demo` flags |
| [BotW/MenuTool/](BotW/MenuTool/) | How the BotW menu was built: the development log by rounds, the world view optimizations |
| [CemuScripting/](CemuScripting/) | This Cemu fork's Python scripting build and its memory viewer |
| [WindWakerHD/](WindWakerHD/) | The Wind Waker HD script port |

## Start here (BotW)

- [GlitchSummary.md](BotW/GlitchSummary.md): every glitch and physics system in one document, in prose.
- [GlitchDecomp.md](BotW/GlitchDecomp.md): its decompiled-code companion, glitch by glitch.
- [MenuToolDecomp.md](BotW/MenuToolDecomp.md): the game systems the menu reads and drives (actors, inventory, flags,
  events, pause screen, camera, physics world, collision, attention), with the code and data from `U-King.rpx`.

## All files

| File | Subject |
|---|---|
| [BotW/Glitches/ApparatusGlitch.md](BotW/Glitches/ApparatusGlitch.md) | Apparatus Storage: an event that never begins |
| [BotW/Glitches/RagdollLock.md](BotW/Glitches/RagdollLock.md) | Ragdoll Lock: a ragdoll nobody switches off |
| [BotW/Glitches/MoonJumpGlitch.md](BotW/Glitches/MoonJumpGlitch.md) | Horse Moon Jump: Link on two horses at once |
| [BotW/Glitches/LockedState.md](BotW/Glitches/LockedState.md) | Locked State: stuck on a mount |
| [BotW/Glitches/HorseSlide.md](BotW/Glitches/HorseSlide.md) | Horse Slide: the ledge guard's plane outlives a ride |
| [BotW/Glitches/SkewGlitch.md](BotW/Glitches/SkewGlitch.md) | Shield-surf skew (snap) |
| [BotW/Glitches/RagdollGlitch.md](BotW/Glitches/RagdollGlitch.md) | The broken ragdoll after shield surf, unequip, warp |
| [BotW/Glitches/RotationBug.md](BotW/Glitches/RotationBug.md) | The Rotation Bug (Boomerang Curse) |
| [BotW/Glitches/boomerang-nan-research.md](BotW/Glitches/boomerang-nan-research.md) | Byte-identical copy of RotationBug.md |
| [BotW/Glitches/boomerang-nan-explanation.md](BotW/Glitches/boomerang-nan-explanation.md) | The boomerang NaN leaving box water, in plain English |
| [BotW/Systems/PlayerSoul.md](BotW/Systems/PlayerSoul.md) | Link's physics body (the "soul") vs his model |
| [BotW/Systems/SpeedCap.md](BotW/Systems/SpeedCap.md) | Speed and spin limits per player state, the ragdoll snap |
| [BotW/Systems/IsPlayedDemoFlags.md](BotW/Systems/IsPlayedDemoFlags.md) | How the `IsPlayed_DemoXXX_X` flags are read and checked |
| [BotW/MenuTool/botw-port.md](BotW/MenuTool/botw-port.md) | The menu's development log (rounds 1-37) |
| [BotW/MenuTool/OPTIMIZATIONS.md](BotW/MenuTool/OPTIMIZATIONS.md) | World view label and drawing optimizations |
| [CemuScripting/scripting-build.md](CemuScripting/scripting-build.md) | Building and using the scripting fork |
| [CemuScripting/memory-engine.md](CemuScripting/memory-engine.md) | Tools → Memory viewer and watches |
| [WindWakerHD/wwhd-port.md](WindWakerHD/wwhd-port.md) | Wind Waker HD port notes |
