// Python scripting code hooks, implemented as debugger breakpoints that never stop the game.
// A DEBUGGER_BP_T_SCRIPT breakpoint traps like a logging breakpoint: debugger_enterTW hands
// the address to Scripting::OnCodeHook (which copies the script's memory ranges) and then
// steps over the original instruction, so the game keeps running.
#include "Common/precompiled.h"
#include "Cafe/HW/Espresso/Debugger/Debugger.h"
#include "Cafe/HW/Espresso/Recompiler/PPCRecompiler.h"
#include "scripting/GuestMemory.h"
#include "scripting/Scripting.h"
#include "Cafe/HW/Espresso/PPCState.h"
#include "Cafe/OS/libs/coreinit/coreinit_SysHeap.h"
#include "Cafe/Filesystem/fsc.h"

#include <fmt/format.h>

namespace
{
// The recompiler records one contiguous PPC range per compiled function, but a function can
// also contain code it reached through a tail jump (a `b` thunk) or an inlined call. Writing
// a breakpoint only invalidates functions whose recorded range covers the address, so such a
// copy keeps running the old instruction and the hook never fires (seen with cCcS::Move,
// reached from the `b` thunk at 0x02518798 in Wind Waker HD). Drop all compiled code instead;
// it is recompiled on demand, at the cost of one short stutter when a hook is added or removed.
void InvalidateAllCompiledCode()
{
	PPCRecompiler_invalidateRange(PPC_REC_CODE_AREA_START, PPC_REC_CODE_AREA_END);
}

bool InstallScriptHook(uint32_t address, int64_t expectedOpcode, std::string& error)
{
	if (!GuestMemory::IsTitleActive() || !GuestMemory::IsAccessible(address, 4))
	{
		error = fmt::format("0x{:08X} is not mapped game memory", address);
		return false;
	}
	debugger_lockBreakpoints();
	const uint32 opcode = debugger_getAddressOriginalOpcode(address);
	if (expectedOpcode >= 0 && opcode != static_cast<uint32>(expectedOpcode))
	{
		debugger_unlockBreakpoints();
		error = fmt::format("The instruction at 0x{:08X} is 0x{:08X}, not the expected 0x{:08X}; "
			"is this the right game executable?", address, opcode, static_cast<uint32>(expectedOpcode));
		return false;
	}
	debugger_createCodeBreakpoint(address, DEBUGGER_BP_T_SCRIPT);
	if (DebuggerBreakpoint* bp = debugger_getFirstBP(address, DEBUGGER_BP_T_SCRIPT))
		bp->comment = L"Python script code hook";
	debugger_unlockBreakpoints();
	InvalidateAllCompiledCode();
	return true;
}

void RemoveScriptHook(uint32_t address)
{
	if (!GuestMemory::IsTitleActive())
		return;
	debugger_lockBreakpoints();
	DebuggerBreakpoint* bp = debugger_getFirstBP(address, DEBUGGER_BP_T_SCRIPT);
	const BreakpointId id = bp ? bp->id : 0;
	debugger_unlockBreakpoints();
	if (id)
	{
		debugger_deleteBreakpoint(id);
		InvalidateAllCompiledCode();     // stale copies would otherwise keep trapping into the interpreter
	}
}
}

// memory.call: runs a game function on this emulated CPU thread (OnFrame is called from GX2SwapScanBuffers).
// PPCCore_executeCallbackInternal only keeps LR, the instruction pointer and a stack save area, so every register
// the caller may rely on is restored here.
static bool CallGuestFunction(uint32_t address, const uint32_t* gpr, size_t gprCount, const double* fpr, size_t fprCount,
	uint32_t& r3, double& f1, std::string& error)
{
	PPCInterpreter_t* hCPU = PPCInterpreter_getCurrentInstance();
	if (!hCPU)
	{
		error = "Guest calls can only run on an emulated CPU thread";
		return false;
	}
	uint32 savedGpr[32];
	FPR_t savedFpr[32];
	uint8 savedCr[32];
	std::memcpy(savedGpr, hCPU->gpr, sizeof(savedGpr));
	std::memcpy(savedFpr, hCPU->fpr, sizeof(savedFpr));
	std::memcpy(savedCr, hCPU->cr, sizeof(savedCr));
	const uint32 savedXer = hCPU->spr.XER, savedCtr = hCPU->spr.CTR;
	for (size_t i = 0; i < gprCount && i < 8; ++i)
		hCPU->gpr[3 + i] = gpr[i];
	for (size_t i = 0; i < fprCount && i < 8; ++i)
	{
		hCPU->fpr[1 + i].fp0 = fpr[i];
		hCPU->fpr[1 + i].fp1 = fpr[i];
	}
	PPCInterpreter_t* after = PPCCore_executeCallbackInternal(address);
	r3 = after->gpr[3];
	f1 = after->fpr[1].fp0;
	std::memcpy(after->gpr, savedGpr, sizeof(savedGpr));
	std::memcpy(after->fpr, savedFpr, sizeof(savedFpr));
	std::memcpy(after->cr, savedCr, sizeof(savedCr));
	after->spr.XER = savedXer;
	after->spr.CTR = savedCtr;
	return true;
}

static int64_t GuestOpcode(uint32_t address)
{
	if (!GuestMemory::IsTitleActive() || !GuestMemory::IsAccessible(address, 4))
		return -1;
	debugger_lockBreakpoints();
	const uint32 opcode = debugger_getAddressOriginalOpcode(address);
	debugger_unlockBreakpoints();
	return opcode;
}

static uint32_t GuestAllocate(uint32_t size)
{
	return MEMPTR<void>(coreinit::OSAllocFromSystem(size, 0x40)).GetMPTR();
}

static void GuestRelease(uint32_t address)
{
	coreinit::OSFreeToSystem(MEMPTR<void>(address).GetPtr());
}

// cemu.files: the running title's files through the virtual file system (it locks itself; any thread).
static bool ReadGameFile(const std::string& path, std::vector<uint8_t>& data)
{
	if (!GuestMemory::IsTitleActive())
		return false;
	auto file = fsc_extractFile(path.c_str());
	if (!file)
		return false;
	data = std::move(*file);
	return true;
}

static bool ListGameFolder(const std::string& path, std::vector<std::pair<std::string, bool>>& entries)
{
	if (!GuestMemory::IsTitleActive())
		return false;
	sint32 status = 0;
	FSCVirtualFile* folder = fsc_openDirIterator(path.c_str(), &status);
	if (!folder)
		return false;
	FSCDirEntry entry;
	while (fsc_nextDir(folder, &entry))
		entries.emplace_back(std::string(entry.GetPath()), entry.isDirectory);
	fsc_close(folder);
	return true;
}

void debugger_registerScriptCodeHooks()
{
	Scripting::GuestCallBackend calls;
	calls.call = CallGuestFunction;
	calls.opcode = GuestOpcode;
	calls.allocate = GuestAllocate;
	calls.release = GuestRelease;
	Scripting::SetGuestCallBackend(calls);
	Scripting::GameFileBackend files;
	files.read = ReadGameFile;
	files.list = ListGameFolder;
	Scripting::SetGameFileBackend(files);
	Scripting::CodeHookBackend backend;
	backend.install = InstallScriptHook;
	backend.remove = RemoveScriptHook;
	Scripting::SetCodeHookBackend(backend);
}
