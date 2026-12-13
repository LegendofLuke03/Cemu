#pragma once
#include <cstdint>
#include <string>

namespace CafeSystem
{
inline uint64_t GetForegroundTitleId() { return 0x0005000010143500; }
inline uint16_t GetForegroundTitleVersion() { return 0; }
inline uint32_t GetRPXHashUpdated() { return 0xb1c033dd; }
inline uint32_t GetRPXHashBase() { return 0xb1c033dd; }
inline std::string GetForegroundTitleName() { return "Host test"; }
}
