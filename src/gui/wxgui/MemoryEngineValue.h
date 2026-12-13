#pragma once

#include <algorithm>
#include <bit>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

// UI-independent conversion rules shared by the hex editor, watches and search.
namespace MemoryEngineValue
{
inline std::string Trim(std::string_view text)
{
	const auto first = text.find_first_not_of(" \t\r\n");
	return first == std::string_view::npos ? "" : std::string(text.substr(first, text.find_last_not_of(" \t\r\n") - first + 1));
}

inline uint64_t Unsigned(std::string text, int base = 10)
{
	text = Trim(text);
	if (text.starts_with("0x") || text.starts_with("0X"))
	{
		text.erase(0, 2);
		base = 16;
	}
	uint64_t value{};
	const auto result = std::from_chars(text.data(), text.data() + text.size(), value, base);
	if (text.empty() || result.ec != std::errc{} || result.ptr != text.data() + text.size())
		throw std::invalid_argument("Invalid unsigned number");
	return value;
}

inline uint32_t Address(const std::string& text)
{
	const uint64_t value = Unsigned(text, 16);
	if (!value || value > UINT32_MAX)
		throw std::invalid_argument("Address must be nonzero and fit in 32 bits");
	return static_cast<uint32_t>(value);
}

inline int64_t Offset(std::string text)
{
	text = Trim(text);
	const bool negative = !text.empty() && text[0] == '-';
	if (negative || (!text.empty() && text[0] == '+'))
		text.erase(0, 1);
	const uint64_t value = Unsigned(text, 16);
	if (value > UINT32_MAX)
		throw std::invalid_argument("Pointer offset exceeds 32 bits");
	return negative ? -static_cast<int64_t>(value) : static_cast<int64_t>(value);
}

struct AddressExpression
{
	uint32_t base;
	std::vector<int64_t> offsets;
};

inline AddressExpression ParseExpression(const std::string& expression)
{
	if (expression.empty() || expression.size() > 512 || expression.back() == ',')
		throw std::invalid_argument("Enter a base address followed by comma-separated pointer offsets");
	std::istringstream input(expression);
	std::string part;
	std::getline(input, part, ',');
	AddressExpression result{Address(part), {}};
	while (std::getline(input, part, ','))
	{
		if (result.offsets.size() == 16)
			throw std::invalid_argument("Pointer chains are limited to 16 steps");
		result.offsets.push_back(Offset(part));
	}
	return result;
}

inline uint32_t PointerTarget(uint32_t pointer, int64_t offset)
{
	if (!pointer) throw std::invalid_argument("Null pointer");
	// Offset() bounds offsets to signed 32-bit magnitudes, avoiding host overflow.
	if (offset < -static_cast<int64_t>(UINT32_MAX) || offset > UINT32_MAX)
		throw std::invalid_argument("Pointer offset exceeds 32 bits");
	const int64_t target = static_cast<int64_t>(pointer) + offset;
	if (target <= 0 || target > UINT32_MAX)
		throw std::invalid_argument("Pointer arithmetic exceeds guest address space");
	return static_cast<uint32_t>(target);
}

inline size_t Size(std::string_view type)
{
	if (type == "u8" || type == "s8") return 1;
	if (type == "u16" || type == "s16") return 2;
	if (type == "u32" || type == "s32" || type == "f32") return 4;
	if (type == "u64" || type == "s64" || type == "f64") return 8;
	if (type == "string") return 32;
	if (type == "bytes") return 16;
	throw std::invalid_argument("Unknown value type");
}

inline std::vector<uint8_t> Encode(const std::string& type, std::string text)
{
	const size_t size = Size(type);
	if (type == "string")
	{
		if (text.size() >= size)
			throw std::invalid_argument("Strings must be shorter than 32 UTF-8 bytes");
		std::vector<uint8_t> bytes(text.begin(), text.end());
		bytes.push_back(0);
		return bytes;
	}
	if (type == "bytes")
	{
		std::istringstream input(text);
		std::vector<uint8_t> bytes;
		std::string token;
		while (input >> token)
		{
			const auto value = Unsigned(token, 16);
			if (value > 255 || bytes.size() == 256)
				throw std::invalid_argument("Enter 1 to 256 hexadecimal bytes separated by spaces");
			bytes.push_back(static_cast<uint8_t>(value));
		}
		if (bytes.empty())
			throw std::invalid_argument("Enter hexadecimal bytes separated by spaces");
		return bytes;
	}
	uint64_t value{};
	text = Trim(text);
	if (type[0] == 'f')
	{
		std::istringstream input(text);
		input.imbue(std::locale::classic());
		double number{};
		if (!(input >> number) || !input.eof() || !std::isfinite(number))
			throw std::invalid_argument("Enter a finite floating-point number");
		if (size == 4)
		{
			const float f = static_cast<float>(number);
			if (!std::isfinite(f)) throw std::invalid_argument("Value exceeds float32 range");
			value = std::bit_cast<uint32_t>(f);
		}
		else value = std::bit_cast<uint64_t>(number);
	}
	else if (type[0] == 's')
	{
		const bool negative = !text.empty() && text[0] == '-';
		if (negative) text.erase(0, 1);
		const auto magnitude = Unsigned(text);
		const uint64_t boundary = uint64_t{1} << (size * 8 - 1);
		if (magnitude > boundary - (negative ? 0 : 1))
			throw std::invalid_argument("Value exceeds signed type range");
		value = negative ? uint64_t{0} - magnitude : magnitude;
	}
	else
	{
		value = Unsigned(text);
		if (size < 8 && value >= (uint64_t{1} << (size * 8)))
			throw std::invalid_argument("Value exceeds unsigned type range");
	}
	std::vector<uint8_t> bytes(size);
	for (size_t i = 0; i < size; ++i)
		bytes[size - 1 - i] = static_cast<uint8_t>(value >> (i * 8));
	return bytes;
}

inline std::string Decode(const std::string& type, const std::vector<uint8_t>& bytes)
{
	if (bytes.size() < Size(type)) throw std::invalid_argument("Insufficient bytes");
	if (type == "string")
	{
		std::string text;
		for (const uint8_t c : bytes)
		{
			if (!c) break;
			text.push_back(c >= 32 && c < 127 ? static_cast<char>(c) : '.');
		}
		return text;
	}
	std::ostringstream out;
	out.imbue(std::locale::classic());
	if (type == "bytes")
	{
		for (size_t i = 0; i < bytes.size(); ++i)
			out << (i ? " " : "") << std::hex << std::uppercase << std::setfill('0') << std::setw(2) << unsigned(bytes[i]);
		return out.str();
	}
	uint64_t value{};
	const auto size = Size(type);
	for (size_t i = 0; i < size; ++i) value = (value << 8) | bytes[i];
	if (type == "f32") out << std::setprecision(9) << std::bit_cast<float>(static_cast<uint32_t>(value));
	else if (type == "f64") out << std::setprecision(17) << std::bit_cast<double>(value);
	else if (type[0] == 's')
	{
		if (size < 8 && (value & (uint64_t{1} << (size * 8 - 1)))) value |= UINT64_MAX << (size * 8);
		out << std::bit_cast<int64_t>(value);
	}
	else out << value;
	return out.str();
}
// The caller includes pattern.size()-1 overlap bytes between adjacent chunks.
// Return every byte-aligned or unaligned match, stopping at the caller's result cap.
inline std::vector<size_t> FindMatches(const std::vector<uint8_t>& bytes, const std::vector<uint8_t>& pattern, size_t limit)
{
	if (pattern.empty()) throw std::invalid_argument("Empty search pattern");
	std::vector<size_t> result;
	auto position = bytes.begin();
	while (position != bytes.end() && result.size() < limit)
	{
		position = std::search(position, bytes.end(), pattern.begin(), pattern.end());
		if (position == bytes.end()) break;
		result.push_back(static_cast<size_t>(std::distance(bytes.begin(), position)));
		++position;
	}
	return result;
}

// Change flashes for the hex grid and watch list: a value that changes lights up (Rose, Fell, or
// Changed for non-numeric values) at full strength, then fades by one step per refresh.
enum class FlashKind : int8_t { Same, Rose, Fell, Changed };   // not None: X11 defines it
struct Flash
{
	int8_t level = 0;
	FlashKind kind = FlashKind::Same;
};
inline void Step(Flash& flash, FlashKind change, int8_t steps)
{
	if (change != FlashKind::Same)
	{
		flash.level = steps;
		flash.kind = change;
	}
	else if (flash.level > 0 && --flash.level == 0)
		flash.kind = FlashKind::Same;
}
inline FlashKind ByteChange(uint8_t before, uint8_t after)
{
	return after == before ? FlashKind::Same : after > before ? FlashKind::Rose : FlashKind::Fell;
}
// Decoded values (as Decode prints them): numbers compare numerically, anything else is Changed.
inline FlashKind ValueChange(const std::string& before, const std::string& after)
{
	if (before == after) return FlashKind::Same;
	auto number = [](const std::string& text, double& value) {
		std::istringstream in(text);
		in.imbue(std::locale::classic());
		in >> value;
		return !text.empty() && !in.fail() && in.eof();
	};
	double a{}, b{};
	if (!number(before, a) || !number(after, b) || std::isnan(a) || std::isnan(b) || a == b) return FlashKind::Changed;
	return b > a ? FlashKind::Rose : FlashKind::Fell;
}

inline bool IsNumeric(std::string_view type) { return type != "string" && type != "bytes"; }
inline bool IsFloat(std::string_view type) { return type == "f32" || type == "f64"; }

// Integers as 0x-prefixed hexadecimal (two's complement for signed types); other types as Decode.
inline std::string DecodeHex(const std::string& type, const std::vector<uint8_t>& bytes)
{
	if (!IsNumeric(type) || IsFloat(type)) return Decode(type, bytes);
	if (bytes.size() < Size(type)) throw std::invalid_argument("Insufficient bytes");
	uint64_t value{};
	for (size_t i = 0; i < Size(type); ++i) value = (value << 8) | bytes[i];
	std::ostringstream out;
	out << "0x" << std::hex << std::uppercase << std::setfill('0') << std::setw(static_cast<int>(Size(type) * 2)) << value;
	return out.str();
}

// ---- Pointer chains ---------------------------------------------------------------------------
// One level of a chain: the pointer read at `at`, plus `offset`, gives `target`.
struct ChainStep
{
	uint32_t at{}, pointer{}, target{};
	int64_t offset{};
	bool read = false;                   // the pointer at `at` was readable
	bool ok = false;                     // ... and pointer + offset is a valid address
	std::string error;
};

// Follows base,offset,offset... one level at a time, recording every level (also the failing one).
// read32 reads a big-endian u32 at an address, returning false with an error message on failure.
inline bool WalkChain(const AddressExpression& chain, const std::function<bool(uint32_t, uint32_t&, std::string&)>& read32,
	std::vector<ChainStep>& steps, uint32_t& address, std::string& error)
{
	steps.clear();
	address = chain.base;
	for (const auto offset : chain.offsets)
	{
		ChainStep step;
		step.at = address;
		step.offset = offset;
		if (!read32(address, step.pointer, step.error))
		{
			error = step.error;
			steps.push_back(step);
			return false;
		}
		step.read = true;
		try { step.target = PointerTarget(step.pointer, offset); }
		catch (const std::exception& e)
		{
			step.error = error = e.what();
			steps.push_back(step);
			return false;
		}
		step.ok = true;
		address = step.target;
		steps.push_back(step);
	}
	return true;
}

inline std::string FormatExpression(uint32_t base, const std::vector<int64_t>& offsets)
{
	std::ostringstream out;
	out << std::hex << std::uppercase << std::setfill('0') << std::setw(8) << base;
	for (const auto offset : offsets)
		out << ',' << (offset < 0 ? "-" : "") << std::hex << std::uppercase << (offset < 0 ? -offset : offset);
	return out.str();
}

// ---- Scans (first scan / next scan) --------------------------------------------------------------
enum class Scan : int8_t { Exact, Bigger, Smaller, Between, Unknown, IncreasedBy, DecreasedBy, Increased, Decreased, Changed, Unchanged };

struct ScanInfo { Scan scan; const char* label; bool first, next, text, values; };
// values: how many operands it takes (0, 1, or 2 for Between); text: allowed for strings / bytes.
inline const std::vector<ScanInfo>& ScanTypes()
{
	static const std::vector<ScanInfo> types = {
		{Scan::Exact, "Exact value", true, true, true, true},
		{Scan::Bigger, "Bigger than", true, true, false, true},
		{Scan::Smaller, "Smaller than", true, true, false, true},
		{Scan::Between, "Value between", true, true, false, true},
		{Scan::Unknown, "Unknown initial value", true, false, false, false},
		{Scan::IncreasedBy, "Increased by", false, true, false, true},
		{Scan::DecreasedBy, "Decreased by", false, true, false, true},
		{Scan::Increased, "Increased", false, true, false, false},
		{Scan::Decreased, "Decreased", false, true, false, false},
		{Scan::Changed, "Changed", false, true, true, false},
		{Scan::Unchanged, "Unchanged", false, true, true, false}};
	return types;
}
inline const ScanInfo& Info(Scan scan)
{
	for (const auto& info : ScanTypes()) if (info.scan == scan) return info;
	throw std::invalid_argument("Unknown scan type");
}

// A typed number read from big-endian bytes: 'u' unsigned, 's' signed, 'f' floating point.
struct Number
{
	char kind = 'u';
	uint64_t u{};
	int64_t s{};
	double f{};
};

inline Number Load(const std::string& type, const uint8_t* bytes)
{
	const size_t size = Size(type);
	uint64_t raw{};
	for (size_t i = 0; i < size; ++i) raw = (raw << 8) | bytes[i];
	Number n;
	if (type == "f32") { n.kind = 'f'; n.f = std::bit_cast<float>(static_cast<uint32_t>(raw)); }
	else if (type == "f64") { n.kind = 'f'; n.f = std::bit_cast<double>(raw); }
	else if (type[0] == 's')
	{
		n.kind = 's';
		if (size < 8 && (raw & (uint64_t{1} << (size * 8 - 1)))) raw |= UINT64_MAX << (size * 8);
		n.s = std::bit_cast<int64_t>(raw);
	}
	else n.u = raw;
	return n;
}

// A number typed into a scan field: integers in decimal, or hexadecimal when `hex` is set (a 0x
// prefix always works); floats in decimal, rounded to the type (so 0.1 matches a stored f32 0.1).
inline Number ParseNumber(const std::string& type, const std::string& input, bool hex)
{
	if (!IsNumeric(type)) throw std::invalid_argument("Not a numeric type");
	std::string text = Trim(input);
	if (text.empty()) throw std::invalid_argument("Enter a value");
	if (IsFloat(type)) return Load(type, Encode(type, text).data());
	const bool negative = text[0] == '-';
	if (negative) text.erase(0, 1);
	const uint64_t magnitude = Unsigned(text, hex ? 16 : 10);
	if (negative && type[0] == 'u') throw std::invalid_argument("Unsigned types cannot be negative");
	return Load(type, Encode(type, (negative ? "-" : "") + std::to_string(magnitude)).data());
}

// -1, 0, 1, or 2 when unordered (NaN).
inline int Compare(const Number& a, const Number& b)
{
	if (a.kind == 'f')
	{
		if (std::isnan(a.f) || std::isnan(b.f)) return 2;
		return a.f < b.f ? -1 : a.f > b.f ? 1 : 0;
	}
	if (a.kind == 's') return a.s < b.s ? -1 : a.s > b.s ? 1 : 0;
	return a.u < b.u ? -1 : a.u > b.u ? 1 : 0;
}

// old +/- delta in the type's own arithmetic (integers wrap at the type's width; f32 rounds to f32).
inline Number Shifted(const std::string& type, const Number& old, const Number& delta, bool subtract)
{
	if (old.kind == 'f')
	{
		Number n = old;
		const double value = subtract ? old.f - delta.f : old.f + delta.f;
		n.f = type == "f32" ? static_cast<double>(static_cast<float>(value)) : value;
		return n;
	}
	const uint64_t a = old.kind == 's' ? static_cast<uint64_t>(old.s) : old.u;
	const uint64_t d = delta.kind == 's' ? static_cast<uint64_t>(delta.s) : delta.u;
	const uint64_t raw = subtract ? a - d : a + d;
	std::vector<uint8_t> bytes(Size(type));
	for (size_t i = 0; i < bytes.size(); ++i) bytes[bytes.size() - 1 - i] = static_cast<uint8_t>(raw >> (i * 8));
	return Load(type, bytes.data());
}

// What a scan compares against, prepared once per scan.
struct Criteria
{
	Scan scan = Scan::Exact;
	std::string type;
	Number a, b;
	std::vector<uint8_t> pattern;        // bytes / string exact: the literal bytes (strings: no NUL)
	std::vector<std::string> glob;       // string exact with '*': the literal parts between wildcards
	size_t width{};                      // bytes compared and stored per result
};

constexpr size_t StringWidth = 32;       // bytes stored per string result (wildcard / changed scans)

// first: a first scan (no previous values). width: the stored width of the existing results (next scans).
inline Criteria MakeCriteria(const std::string& type, Scan scan, const std::string& value, const std::string& second,
	bool hex, bool first, size_t width = 0)
{
	const ScanInfo& info = Info(scan);
	if (first ? !info.first : !info.next)
		throw std::invalid_argument(std::string(info.label) + (first ? " needs a previous scan" : " is only for a first scan"));
	Size(type);
	Criteria c;
	c.scan = scan;
	c.type = type;
	if (!IsNumeric(type))
	{
		if (!info.text) throw std::invalid_argument(std::string(info.label) + " compares numbers; strings and bytes support exact, changed and unchanged");
		if (scan == Scan::Exact)
		{
			if (type == "bytes") c.pattern = Encode("bytes", value);
			else
			{
				if (value.empty()) throw std::invalid_argument("Enter the text to find");
				if (value.size() > 255) throw std::invalid_argument("Search text is limited to 255 bytes");
				if (value.find('*') != std::string::npos)
				{
					if (value[0] == '*') throw std::invalid_argument("Start the pattern with text before the first *");
					std::string part;
					for (const char ch : value)
					{
						if (ch == '*') { c.glob.push_back(part); part.clear(); }
						else part.push_back(ch);
					}
					c.glob.push_back(part);
					c.pattern.assign(c.glob[0].begin(), c.glob[0].end());
				}
				else c.pattern.assign(value.begin(), value.end());
			}
			c.width = first ? (c.glob.empty() ? c.pattern.size() : StringWidth) : width;
			if (!first && c.glob.empty() && c.pattern.size() > width)
				throw std::invalid_argument("The text is longer than the stored results");
		}
		else c.width = width;
		return c;
	}
	c.width = Size(type);
	if (info.values)
	{
		c.a = ParseNumber(type, value, hex);
		if (scan == Scan::Between)
		{
			c.b = ParseNumber(type, second, hex);
			if (Compare(c.a, c.b) == 1) std::swap(c.a, c.b);
		}
	}
	return c;
}

// The NUL-terminated string at `bytes` (at most `size` bytes) starts with the glob pattern.
inline bool GlobMatch(const std::vector<std::string>& parts, const uint8_t* bytes, size_t size)
{
	size_t length = 0;
	while (length < size && bytes[length]) ++length;
	const std::string_view text(reinterpret_cast<const char*>(bytes), length);
	if (!text.starts_with(parts[0])) return false;
	size_t position = parts[0].size();
	for (size_t i = 1; i < parts.size(); ++i)
	{
		if (parts[i].empty()) continue;
		const auto found = text.find(parts[i], position);
		if (found == std::string_view::npos) return false;
		position = found + parts[i].size();
	}
	return true;
}

// Does the value at `now` (with `available` readable bytes) pass? `before` is the stored previous
// value of the same width (null for a first scan).
inline bool Test(const Criteria& c, const uint8_t* now, size_t available, const uint8_t* before)
{
	// A wildcard string only needs its bytes up to the NUL; everything else its full width.
	if (available < c.width && (c.glob.empty() || c.scan != Scan::Exact)) return false;
	if (c.scan == Scan::Unknown) return true;
	if (c.scan == Scan::Changed) return std::memcmp(now, before, c.width) != 0;
	if (c.scan == Scan::Unchanged) return std::memcmp(now, before, c.width) == 0;
	if (!IsNumeric(c.type))
	{
		if (!c.glob.empty()) return GlobMatch(c.glob, now, available);
		return available >= c.pattern.size() && std::memcmp(now, c.pattern.data(), c.pattern.size()) == 0;
	}
	const Number value = Load(c.type, now);
	switch (c.scan)
	{
	case Scan::Exact: return Compare(value, c.a) == 0;
	case Scan::Bigger: return Compare(value, c.a) == 1;
	case Scan::Smaller: return Compare(value, c.a) == -1;
	case Scan::Between: return Compare(value, c.a) >= 0 && Compare(value, c.a) != 2 && Compare(value, c.b) <= 0;
	default: break;
	}
	const Number old = Load(c.type, before);
	switch (c.scan)
	{
	case Scan::IncreasedBy: return Compare(value, Shifted(c.type, old, c.a, false)) == 0;
	case Scan::DecreasedBy: return Compare(value, Shifted(c.type, old, c.a, true)) == 0;
	case Scan::Increased: return Compare(value, old) == 1;
	case Scan::Decreased: return Compare(value, old) == -1;
	default: return false;
	}
}

// Exact numeric and literal text / byte scans can search for the encoded bytes directly.
inline bool SearchesPattern(const Criteria& c)
{
	return c.scan == Scan::Exact && (!IsNumeric(c.type) || (!IsFloat(c.type)));
}
inline std::vector<uint8_t> SearchPattern(const Criteria& c)
{
	if (!IsNumeric(c.type)) return c.pattern;
	std::vector<uint8_t> bytes(c.width);
	uint64_t raw = c.a.kind == 's' ? static_cast<uint64_t>(c.a.s) : c.a.u;
	for (size_t i = 0; i < bytes.size(); ++i) bytes[bytes.size() - 1 - i] = static_cast<uint8_t>(raw >> (i * 8));
	return bytes;
}

// Offsets of `pattern` in bytes[0, limitOffset) whose guest address (base + offset) is a multiple of align.
inline void FindAligned(const uint8_t* bytes, size_t size, size_t limitOffset, const std::vector<uint8_t>& pattern,
	uint32_t base, uint32_t align, const std::function<bool(size_t)>& found)
{
	if (pattern.empty() || size < pattern.size()) return;
	const uint8_t* end = bytes + size;
	const uint8_t* position = bytes;
	while (true)
	{
		position = std::search(position, end, pattern.begin(), pattern.end());
		if (position == end) return;
		const size_t offset = static_cast<size_t>(position - bytes);
		if (offset >= limitOffset) return;
		if ((uint64_t{base} + offset) % align == 0 && !found(offset)) return;
		++position;
	}
}

}
