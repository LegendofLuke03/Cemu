#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

// Checked Wii U virtual-address access shared by Python and the memory viewer.
// SetTitleActive(false) must run BEFORE the title's MMU ranges are unmapped.
namespace GuestMemory
{
struct Region
{
	uint32_t address;
	uint64_t size;
	std::string name;
};

void SetTitleActive(bool active);
// Lets scripts use a block Cemu allocated for them in its private heap (memory.scratch); cleared with the title.
void AllowRange(uint32_t address, uint32_t size);
void DisallowRange(uint32_t address);
bool IsTitleActive();
bool IsAccessible(uint32_t address, size_t size);
bool Read(uint32_t address, void* output, size_t size, std::string& error);
bool Write(uint32_t address, const void* input, size_t size, std::string& error);
std::vector<Region> GetRegions();
}
