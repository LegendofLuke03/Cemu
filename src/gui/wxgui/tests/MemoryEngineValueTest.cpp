#include "../MemoryEngineValue.h"
#include <cassert>
#include <functional>
#include <map>
using namespace MemoryEngineValue;
int main()
{
	assert(Encode("u32", "0x12345678") == std::vector<uint8_t>({0x12,0x34,0x56,0x78}));
	assert(Encode("s16", "-32768") == std::vector<uint8_t>({0x80,0}));
	assert(Decode("s16", {0xff,0xfe}) == "-2");
	assert(Decode("s64", Encode("s64", "-9223372036854775808")) == "-9223372036854775808");
	assert(Decode("u64", Encode("u64", "18446744073709551615")) == "18446744073709551615");
	assert(Encode("f32", "1.5") == std::vector<uint8_t>({0x3f,0xc0,0,0}));
	assert(Decode("f64", Encode("f64", "-0.25")) == "-0.25");
	assert(Encode("bytes", "00 FF 3a") == std::vector<uint8_t>({0,255,58}));
	assert(Encode("string", "abc") == std::vector<uint8_t>({'a','b','c',0}));
	assert(Address("104782E4") == 0x104782E4);
	assert(Offset("-20") == -32);
	const auto chain = ParseExpression("104782e4, 6a14, -20");
	assert(chain.base == 0x104782e4 && chain.offsets == std::vector<int64_t>({0x6a14, -0x20}));
	assert(PointerTarget(0x10000000, -0x20) == 0x0fffffe0);
	assert(FindMatches({1, 1, 1}, {1, 1}, 100) == std::vector<size_t>({0, 1}));
	assert(FindMatches({0, 1, 1, 1}, {1}, 2) == std::vector<size_t>({1, 2}));
	assert(FindMatches({0}, {0, 1}, 100).empty());
	// First chunk has four candidate positions plus two overlap bytes;
	// the boundary match starting at 3 is returned once, then the next at 6.
	assert(FindMatches({0, 0, 0, 1, 2, 3}, {1, 2, 3}, 100) == std::vector<size_t>({3}));
	assert(FindMatches({2, 3, 1, 2, 3}, {1, 2, 3}, 100) == std::vector<size_t>({2}));
	assert(ByteChange(1, 2) == FlashKind::Rose && ByteChange(2, 1) == FlashKind::Fell && ByteChange(5, 5) == FlashKind::Same);
	assert(ValueChange("10", "12") == FlashKind::Rose && ValueChange("-1.5", "-2") == FlashKind::Fell);
	assert(ValueChange("0", "-0") == FlashKind::Changed && ValueChange("abc", "abd") == FlashKind::Changed);
	assert(ValueChange("7", "7") == FlashKind::Same && ValueChange("1", "1 x") == FlashKind::Changed && ValueChange("", "1") == FlashKind::Changed);
	Flash flash;
	Step(flash, FlashKind::Rose, 3);
	assert(flash.level == 3 && flash.kind == FlashKind::Rose);
	Step(flash, FlashKind::Same, 3);
	Step(flash, FlashKind::Same, 3);
	assert(flash.level == 1 && flash.kind == FlashKind::Rose);
	Step(flash, FlashKind::Same, 3);
	assert(flash.level == 0 && flash.kind == FlashKind::Same);
	Step(flash, FlashKind::Same, 3);
	assert(flash.level == 0);
	Step(flash, FlashKind::Fell, 3);
	Step(flash, FlashKind::Changed, 3);
	assert(flash.level == 3 && flash.kind == FlashKind::Changed);
	// Hex display.
	assert(DecodeHex("u16", {0x12, 0x34}) == "0x1234" && DecodeHex("s8", {0xFF}) == "0xFF" && DecodeHex("f32", Encode("f32", "1.5")) == "1.5");

	// Pointer chains: every level is reported, also the one that fails.
	std::map<uint32_t, uint32_t> ram = {{0x10000000, 0x20000000}, {0x20000010, 0x30000000}, {0x30000004, 0}};
	auto read32 = [&ram](uint32_t address, uint32_t& value, std::string& error) {
		const auto it = ram.find(address);
		if (it == ram.end()) { error = "unmapped"; return false; }
		value = it->second;
		return true;
	};
	std::vector<ChainStep> steps;
	uint32_t resolved{};
	std::string chainError;
	assert(WalkChain(ParseExpression("10000000,10,4"), read32, steps, resolved, chainError) && resolved == 0x30000004);
	assert(steps.size() == 2 && steps[0].at == 0x10000000 && steps[0].pointer == 0x20000000 && steps[0].target == 0x20000010);
	assert(steps[1].at == 0x20000010 && steps[1].target == 0x30000004 && steps[1].ok);
	assert(!WalkChain(ParseExpression("10000000,10,4,8"), read32, steps, resolved, chainError));
	assert(steps.size() == 3 && !steps[2].ok && steps[2].pointer == 0 && chainError == "Null pointer");
	assert(!WalkChain(ParseExpression("10000004,0"), read32, steps, resolved, chainError) && chainError == "unmapped");
	assert(WalkChain(ParseExpression("10000000"), read32, steps, resolved, chainError) && steps.empty() && resolved == 0x10000000);
	assert(FormatExpression(0x104782E4, {0x6A14, -0x20}) == "104782E4,6A14,-20");

	// Scans: typed numbers, hex input, wrap-around, f32 rounding.
	assert(ParseNumber("u16", "1F", true).u == 0x1F && ParseNumber("s8", "-0x10", false).s == -16);
	assert(ParseNumber("f32", "0.1", false).f == static_cast<double>(0.1f));
	const auto u8 = [](uint8_t v) { return std::vector<uint8_t>{v}; };
	{
		const auto c = MakeCriteria("u8", Scan::IncreasedBy, "2", "", false, false, 1);
		const auto now = u8(1), before = u8(255);
		assert(Test(c, now.data(), 1, before.data()));                       // 255 + 2 wraps to 1
	}
	{
		const auto c = MakeCriteria("s16", Scan::Between, "10", "-5", false, true);   // swapped bounds
		const auto in = Encode("s16", "-5"), out = Encode("s16", "11");
		assert(Test(c, in.data(), 2, nullptr) && !Test(c, out.data(), 2, nullptr));
	}
	{
		const auto c = MakeCriteria("f32", Scan::Exact, "0.1", "", false, true);
		const auto hit = Encode("f32", "0.1"), nan = std::vector<uint8_t>{0x7F, 0xC0, 0, 0};
		assert(Test(c, hit.data(), 4, nullptr) && !Test(c, nan.data(), 4, nullptr) && !SearchesPattern(c));
		const auto bigger = MakeCriteria("f32", Scan::Bigger, "0", "", false, true);
		assert(!Test(bigger, nan.data(), 4, nullptr));
	}
	{
		const auto c = MakeCriteria("u32", Scan::Exact, "DEAD", "", true, true);
		assert(SearchesPattern(c) && SearchPattern(c) == std::vector<uint8_t>({0, 0, 0xDE, 0xAD}));
		const auto changed = MakeCriteria("u32", Scan::Changed, "", "", false, false, 4);
		const auto a = Encode("u32", "1"), b = Encode("u32", "2");
		assert(Test(changed, a.data(), 4, b.data()) && !Test(changed, a.data(), 4, a.data()));
		const auto decreased = MakeCriteria("u32", Scan::Decreased, "", "", false, false, 4);
		assert(Test(decreased, a.data(), 4, b.data()) && !Test(decreased, b.data(), 4, a.data()));
		assert(!Test(decreased, a.data(), 3, b.data()));                     // not enough readable bytes
	}
	{
		const auto c = MakeCriteria("string", Scan::Exact, "Li*k", "", false, true);
		assert(c.width == StringWidth && c.pattern == std::vector<uint8_t>({'L', 'i'}));
		const std::string link = std::string("Link") + '\0' + "junk", lin = std::string("Lin") + '\0' + "k";
		assert(Test(c, reinterpret_cast<const uint8_t*>(link.data()), link.size(), nullptr));
		assert(!Test(c, reinterpret_cast<const uint8_t*>(lin.data()), lin.size(), nullptr));   // stops at the NUL
		const auto plain = MakeCriteria("string", Scan::Exact, "Link", "", false, true);
		assert(plain.width == 4 && plain.glob.empty() && SearchesPattern(plain));
		const auto bytes = MakeCriteria("bytes", Scan::Exact, "DE AD", "", false, true);
		assert(bytes.width == 2 && SearchPattern(bytes) == std::vector<uint8_t>({0xDE, 0xAD}));
	}
	{
		const std::vector<uint8_t> memory = {1, 2, 1, 2, 1, 2, 1, 2};
		std::vector<size_t> found;
		FindAligned(memory.data(), memory.size(), memory.size(), {1, 2}, 0x10000002, 4, [&](size_t o) { found.push_back(o); return true; });
		assert(found == std::vector<size_t>({2, 6}));                       // only guest addresses % 4 == 0
		found.clear();
		FindAligned(memory.data(), memory.size(), 3, {1, 2}, 0x10000000, 1, [&](size_t o) { found.push_back(o); return true; });
		assert(found == std::vector<size_t>({0, 2}));                       // starts limited to [0, 3)
	}
	for (const auto& check : std::vector<std::function<void()>>{
		[]{ MakeCriteria("u8", Scan::Changed, "", "", false, true); },          // needs a previous scan
		[]{ MakeCriteria("u8", Scan::Unknown, "", "", false, false, 1); },      // first scan only
		[]{ MakeCriteria("string", Scan::Bigger, "a", "", false, true); },
		[]{ MakeCriteria("string", Scan::Exact, "*x", "", false, true); },
		[]{ MakeCriteria("u8", Scan::Exact, "", "", false, true); },
		[]{ ParseNumber("u8", "-1", false); }, []{ ParseNumber("u8", "100", true); },
		[]{ Encode("u8", "256"); }, []{ Encode("u32", "-1"); },
		[]{ Encode("s8", "128"); }, []{ Encode("s8", "-129"); },
		[]{ Encode("s64", "9223372036854775808"); },
		[]{ Address("100000000"); }, []{ Address("0"); },
		[]{ Encode("f32", "1e100"); }, []{ Encode("f32", "1 trailing"); },
		[]{ Encode("bytes", "100"); },
		[]{ FindMatches({1}, {}, 100); },
		[]{ ParseExpression("104782e4,"); }, []{ ParseExpression("104782e4,,20"); },
		[]{ ParseExpression("104782e4,100000000"); }, []{ ParseExpression(""); },
		[]{ PointerTarget(0, 32); }, []{ PointerTarget(0xFFFFFFF0, 32); },
		[]{ PointerTarget(0x10, -32); }, []{ Encode("string", std::string(32, 'x')); }})
	{
		bool rejected = false;
		try { check(); } catch (const std::invalid_argument&) { rejected = true; }
		assert(rejected);
	}
}
