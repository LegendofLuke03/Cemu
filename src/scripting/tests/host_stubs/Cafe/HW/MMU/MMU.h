#pragma once
#include <cstdint>
#include <string>
#include <vector>

enum class MMU_MEM_AREA_ID
{
	CODE_LOW0, CODE_TRAMPOLINE, CODE_CAVE, CODE_MAIN, MEM2_DATA,
	CEMU_PRIVATE, IOSU_PRIVATE,
};

struct MMURange
{
	uint32_t address;
	uint32_t size;
	MMU_MEM_AREA_ID areaId;
	std::string name;
	bool mapped = true;
	uint32_t getBase() const { return address; }
	uint32_t getSize() const { return size; }
	const std::string& getName() const { return name; }
	bool isMapped() const { return mapped; }
};
extern uint8_t* memory_base;
std::vector<MMURange*> memory_getMMURanges();
