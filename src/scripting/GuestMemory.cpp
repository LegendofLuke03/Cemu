#include "scripting/GuestMemory.h"

#include "Cafe/HW/MMU/MMU.h"

#include <algorithm>
#include <cstring>
#include <mutex>
#include <shared_mutex>

namespace GuestMemory
{
namespace
{
std::shared_mutex s_accessMutex;
bool s_titleActive = false;
// Blocks Cemu handed to scripts (memory.scratch) inside its private system heap: readable and writable.
std::vector<std::pair<uint32_t, uint32_t>> s_allowed;

const std::pair<uint32_t, uint32_t>* Allowed(uint64_t cursor)
{
	for (const auto& block : s_allowed)
		if (cursor >= block.first && cursor < uint64_t{block.first} + block.second)
			return &block;
	return nullptr;
}

bool IsPublic(const MMURange& region)
{
	return region.areaId != MMU_MEM_AREA_ID::CEMU_PRIVATE &&
		region.areaId != MMU_MEM_AREA_ID::IOSU_PRIVATE;
}

bool IsCode(const MMURange& region)
{
	return region.areaId == MMU_MEM_AREA_ID::CODE_LOW0 ||
		region.areaId == MMU_MEM_AREA_ID::CODE_TRAMPOLINE ||
		region.areaId == MMU_MEM_AREA_ID::CODE_CAVE ||
		region.areaId == MMU_MEM_AREA_ID::CODE_MAIN;
}

bool Check(uint32_t address, size_t size, bool write, std::string* error)
{
	auto fail = [error](const char* message) {
		if (error)
			*error = message;
		return false;
	};
	if (!s_titleActive || !memory_base)
		return fail("No title is running");
	// Use 64-bit arithmetic: MMURange::getEnd() wraps for the last 4 KiB.
	if (size > uint64_t{0x100000000} - address)
		return fail("The address range overflows the 32-bit Wii U address space");
	if (size == 0)
		return true;
	const uint64_t end = uint64_t{address} + size;
	uint64_t cursor = address;
	const auto regions = memory_getMMURanges();
	while (cursor < end)
	{
		const MMURange* containing = nullptr;
		for (const auto* region : regions)
		{
			const uint64_t regionEnd = uint64_t{region->getBase()} + region->getSize();
			if (region->isMapped() && IsPublic(*region) && cursor >= region->getBase() && cursor < regionEnd)
			{
				containing = region;
				break;
			}
		}
		if (!containing)
		{
			if (const auto* block = Allowed(cursor))
			{
				cursor = std::min(end, uint64_t{block->first} + block->second);
				continue;
			}
			return fail("The address range includes unmapped or emulator-private memory");
		}
		if (write && IsCode(*containing))
			return fail("Code writes are disabled; use a graphic pack patch so the CPU code cache stays valid");
		cursor = std::min(end, uint64_t{containing->getBase()} + containing->getSize());
	}
	return true;
}
}

void SetTitleActive(bool active)
{
	std::unique_lock lock(s_accessMutex);
	s_titleActive = active;
	if (!active)
		s_allowed.clear();
}

void AllowRange(uint32_t address, uint32_t size)
{
	std::unique_lock lock(s_accessMutex);
	s_allowed.emplace_back(address, size);
}

void DisallowRange(uint32_t address)
{
	std::unique_lock lock(s_accessMutex);
	std::erase_if(s_allowed, [address](const auto& block) { return block.first == address; });
}

bool IsTitleActive()
{
	std::shared_lock lock(s_accessMutex);
	return s_titleActive;
}

bool IsAccessible(uint32_t address, size_t size)
{
	std::shared_lock lock(s_accessMutex);
	return Check(address, size, false, nullptr);
}

bool Read(uint32_t address, void* output, size_t size, std::string& error)
{
	std::shared_lock lock(s_accessMutex);
	error.clear();
	if (!Check(address, size, false, &error))
		return false;
	if (size && !output)
	{
		error = "Missing read buffer";
		return false;
	}
	if (size)
		std::memcpy(output, memory_base + address, size);
	return true;
}

bool Write(uint32_t address, const void* input, size_t size, std::string& error)
{
	std::unique_lock lock(s_accessMutex);
	error.clear();
	if (!Check(address, size, true, &error))
		return false;
	if (size && !input)
	{
		error = "Missing write buffer";
		return false;
	}
	if (size)
		std::memcpy(memory_base + address, input, size);
	return true;
}

std::vector<Region> GetRegions()
{
	std::shared_lock lock(s_accessMutex);
	std::vector<Region> result;
	if (!s_titleActive || !memory_base)
		return result;
	for (const auto* region : memory_getMMURanges())
		if (region->isMapped() && IsPublic(*region))
			result.push_back({region->getBase(), region->getSize(), std::string(region->getName())});
	return result;
}
}
