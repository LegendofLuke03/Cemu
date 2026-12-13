#include "scripting/ScriptFastGuest.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <unordered_set>

namespace ScriptFast
{
namespace
{
uint32_t Be32(const uint8_t* p)
{
	return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) | (uint32_t(p[2]) << 8) | p[3];
}

uint16_t Be16(const uint8_t* p)
{
	return uint16_t((p[0] << 8) | p[1]);
}

uint64_t Be64(const uint8_t* p)
{
	return (uint64_t(Be32(p)) << 32) | Be32(p + 4);
}

double BeF(const uint8_t* p)
{
	const uint32_t bits = Be32(p);
	float value;
	std::memcpy(&value, &bits, 4);
	return value;
}

bool ReadInto(const Guest& guest, uint32_t address, size_t size, std::vector<uint8_t>& out)
{
	out.resize(size);
	return size == 0 || guest.Read(address, out.data(), size);
}

constexpr double kPi = 3.14159265358979323846;
}

uint32_t Guest::U32(uint32_t address) const
{
	uint8_t bytes[4];
	return Accessible(address, 4) && Read(address, bytes, 4) ? Be32(bytes) : 0;
}

uint8_t Guest::U8(uint32_t address) const
{
	uint8_t value = 0;
	return Accessible(address, 1) && Read(address, &value, 1) ? value : 0;
}

float Guest::F32(uint32_t address) const
{
	uint8_t bytes[4];
	if (!Accessible(address, 4) || !Read(address, bytes, 4))
		return std::numeric_limits<float>::quiet_NaN();
	return static_cast<float>(BeF(bytes));
}

// ------------------------------------------------------------------------------- botw.livecollision.mesh_triangles
namespace
{
// livecollision.valid: non-zero, 4-byte aligned, readable.
bool LcValid(const Guest& guest, uint32_t address, uint64_t size)
{
	return address && !(address & 3) && size <= 0xFFFFFFFFu && guest.Accessible(address, static_cast<size_t>(size));
}
}

bool MeshTriangles(const Guest& guest, uint32_t shape, const double columns[9], const double translation[3],
	bool materials, std::vector<float>& out, std::vector<uint32_t>& words)
{
	const uint32_t tree = shape + 0x50;
	if (!LcValid(guest, tree, 0x84))
		return false;
	uint8_t head[0x84];
	if (!guest.Read(tree, head, sizeof(head)))
		return false;
	const double domMin[3] = {BeF(head + 0x10), BeF(head + 0x14), BeF(head + 0x18)};
	const double domMax[3] = {BeF(head + 0x20), BeF(head + 0x24), BeF(head + 0x28)};
	const uint32_t sectionsAt = Be32(head + 0x3C), sectionCount = Be32(head + 0x40);
	const uint32_t primsAt = Be32(head + 0x48), primCount = Be32(head + 0x4C);
	const uint32_t sharedIndexAt = Be32(head + 0x54), sharedIndexCount = Be32(head + 0x58);
	const uint32_t packedAt = Be32(head + 0x60), packedCount = Be32(head + 0x64);
	const uint32_t sharedAt = Be32(head + 0x6C), sharedCount = Be32(head + 0x70);
	if (!(sectionCount > 0 && sectionCount < 65536 && LcValid(guest, sectionsAt, 0x60ull * sectionCount)
		&& primCount > 0 && primCount < 0x400000 && LcValid(guest, primsAt, 4ull * primCount)))
		return false;
	std::vector<uint8_t> sections, prims, packed, shared, sharedIndex, runs;
	if (!ReadInto(guest, sectionsAt, 0x60ull * sectionCount, sections) || !ReadInto(guest, primsAt, 4ull * primCount, prims))
		return false;
	if (!(packedCount > 0 && packedCount < 0x1000000 && LcValid(guest, packedAt, 4ull * packedCount)
		&& ReadInto(guest, packedAt, 4ull * packedCount, packed)))
		packed.clear();
	if (!(sharedCount > 0 && sharedCount < 0x1000000 && LcValid(guest, sharedAt, 8ull * sharedCount)
		&& ReadInto(guest, sharedAt, 8ull * sharedCount, shared)))
		shared.clear();
	if (!(sharedIndexCount > 0 && sharedIndexCount < 0x1000000 && LcValid(guest, sharedIndexAt, 2ull * sharedIndexCount)
		&& ReadInto(guest, sharedIndexAt, 2ull * sharedIndexCount, sharedIndex)))
		sharedIndex.clear();
	const size_t packedN = packed.size() / 4, sharedN = shared.size() / 8, sharedIndexN = sharedIndex.size() / 2;
	const double ex = (domMax[0] - domMin[0]) / 0x1FFFFF, ey = (domMax[1] - domMin[1]) / 0x1FFFFF,
		ez = (domMax[2] - domMin[2]) / 0x3FFFFF;
	// mesh_palette
	std::vector<uint32_t> palette;
	uint32_t fallback = 0;
	if (materials)
	{
		fallback = guest.U32(shape + 0xC);
		if (guest.U8(shape + 0x1E))
		{
			const uint32_t pointer = guest.U32(shape + 0x2C), count = guest.U32(shape + 0x30);
			std::vector<uint8_t> raw;
			if (count > 0 && count <= 256 && LcValid(guest, pointer, 4ull * count) && ReadInto(guest, pointer, 4ull * count, raw))
				for (uint32_t i = 0; i < count; ++i)
					palette.push_back(Be32(raw.data() + 4 * i));
		}
		if (!palette.empty())
		{
			const uint32_t runsAt = Be32(head + 0x78), runCount = Be32(head + 0x7C);
			if (!(runCount > 0 && runCount < 0x100000 && LcValid(guest, runsAt, 8ull * runCount)
				&& ReadInto(guest, runsAt, 8ull * runCount, runs)))
				runs.clear();
		}
	}
	const double* c = columns;
	const double* t = translation;
	std::vector<double> vertices;
	uint32_t sectionWords[256];
	for (uint32_t index = 0; index < sectionCount; ++index)
	{
		const uint8_t* base = sections.data() + 0x60 * index;
		const double ox = BeF(base + 0x30), oy = BeF(base + 0x34), oz = BeF(base + 0x38);
		const double sx = BeF(base + 0x3C), sy = BeF(base + 0x40), sz = BeF(base + 0x44);
		const uint32_t firstPacked = Be32(base + 0x48), sharedWord = Be32(base + 0x4C), primWord = Be32(base + 0x50),
			runWord = Be32(base + 0x54);
		const uint32_t packedHere = base[0x58], sharedHere = base[0x59];
		if (materials)
		{
			std::fill(std::begin(sectionWords), std::end(sectionWords), fallback);
			const size_t from = 8ull * (runWord >> 8), to = std::min<size_t>(8ull * ((runWord >> 8) + (runWord & 0xFF)), runs.size());
			for (size_t at = from; at + 6 <= to; at += 8)
			{
				const uint32_t value = Be32(runs.data() + at);
				const uint32_t first = runs[at + 4], count = runs[at + 5];
				const uint32_t pick = value >> 8 & 0xFF;
				if (pick < palette.size())
					for (uint32_t k = first; k < std::min<uint32_t>(first + count, 256); ++k)
						sectionWords[k] = palette[pick];
			}
		}
		// local vertices: this section's packed ones, then its shared ones; placed (world space)
		vertices.clear();
		auto place = [&](double x, double y, double z) {
			vertices.push_back(c[0] * x + c[3] * y + c[6] * z + t[0]);
			vertices.push_back(c[1] * x + c[4] * y + c[7] * z + t[1]);
			vertices.push_back(c[2] * x + c[5] * y + c[8] * z + t[2]);
		};
		for (size_t k = firstPacked; k < std::min<size_t>(size_t(firstPacked) + packedHere, packedN); ++k)
		{
			const uint32_t v = Be32(packed.data() + 4 * k);
			place(ox + sx * (v & 0x7FF), oy + sy * (v >> 11 & 0x7FF), oz + sz * (v >> 22));
		}
		const uint32_t firstShared = sharedWord >> 8;
		bool broken = false;
		for (size_t k = firstShared; k < std::min<size_t>(size_t(firstShared) + sharedHere, sharedIndexN); ++k)
		{
			const uint16_t which = Be16(sharedIndex.data() + 2 * k);
			if (which >= sharedN)
			{
				broken = true;                // Python raises IndexError here; leave the section out
				break;
			}
			const uint64_t v = Be64(shared.data() + 8 * size_t(which));
			place(domMin[0] + ex * double(v & 0x1FFFFF), domMin[1] + ey * double(v >> 21 & 0x1FFFFF),
				domMin[2] + ez * double(v >> 42 & 0x3FFFFF));
		}
		if (broken)
			continue;
		const size_t top = vertices.size() / 3;
		const size_t start = 4ull * (primWord >> 8);
		const size_t end = std::min<size_t>(start + 4ull * (primWord & 0xFF), prims.size());
		for (size_t at = start; at + 4 <= end; at += 4)
		{
			const uint8_t a = prims[at], b = prims[at + 1], cc = prims[at + 2], d = prims[at + 3];
			if (a == b || (b == cc && cc != d) || std::max({a, b, cc, d}) >= top || (a == 0xDE && b == 0xAD && cc == 0xDE))
				continue;
			auto put = [&](uint8_t i) {
				out.push_back(static_cast<float>(vertices[3 * i]));
				out.push_back(static_cast<float>(vertices[3 * i + 1]));
				out.push_back(static_cast<float>(vertices[3 * i + 2]));
			};
			put(a), put(b), put(cc);
			if (d != cc)
				put(a), put(cc), put(d);
			if (materials)
			{
				const uint32_t word = sectionWords[(at - start) / 4];
				words.push_back(word);
				if (d != cc)
					words.push_back(word);
			}
		}
	}
	return true;
}

// ----------------------------------------------------------------------------------------- botw.actors (actor list)
namespace
{
constexpr uint32_t kMaxProcs = 4000;

// actors.valid: a guest data address 0x10000000 - 0xC0000000, 4-byte aligned, readable.
bool AValid(const Guest& guest, uint32_t address, uint64_t size = 4)
{
	return address >= 0x10000000u && address < 0xC0000000u && !(address & 3) && size <= 0xFFFFFFFFu
		&& guest.Accessible(address, static_cast<size_t>(size));
}

bool MatrixOk(const double v[12])
{
	for (int i = 0; i < 12; ++i)
		if (!std::isfinite(v[i]))
			return false;
	for (int row = 0; row < 3; ++row)
	{
		const double* r = v + 4 * row;
		const double length = std::sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2]);
		if (!(0.9 < length && length < 1.1))
			return false;
	}
	return true;
}

bool IsBody(const Guest& guest, uint32_t address)
{
	if (!AValid(guest, address, 0x130))
		return false;
	uint8_t raw[16];
	if (!guest.Read(address + 0x10, raw, 16))
		return false;
	const uint32_t shape = Be32(raw), motion = Be32(raw + 8), parent = Be32(raw + 12);
	return motion == address + 0xF0 && parent == 0 && AValid(guest, shape, 0x40);
}

std::string ReadName(const Guest& guest, uint32_t proc)
{
	if (!AValid(guest, proc, 0x50))
		return "";
	for (uint32_t at : {guest.U32(proc + 4), guest.U32(proc), proc + 0x10})
	{
		if (!AValid(guest, at, 0x40))
			continue;
		char raw[0x40];
		if (!guest.Read(at, raw, sizeof(raw)))
			continue;
		size_t length = 0;
		while (length < sizeof(raw) && raw[length])
			++length;
		const auto alpha = [](unsigned char ch) { return (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z'); };
		bool printable = length >= 3 && length < 63 && alpha(static_cast<unsigned char>(raw[0]));
		for (size_t i = 0; printable && i < length; ++i)
			printable = static_cast<unsigned char>(raw[i]) > 32 && static_cast<unsigned char>(raw[i]) < 127;
		if (printable)
			return std::string(raw, length);
	}
	return "";
}

std::vector<uint32_t> Procs(const Guest& guest, uint32_t procManager)
{
	std::vector<uint32_t> found;
	// game.pointer: a readable word that points somewhere readable
	const uint32_t mgr = guest.Accessible(procManager, 4) ? guest.U32(procManager) : 0;
	if (!mgr || !guest.Accessible(mgr, 4) || !guest.Accessible(mgr + 0x64, 8))
		return found;
	const int32_t count = static_cast<int32_t>(guest.U32(mgr + 0x64));
	const uint32_t base = guest.U32(mgr + 0x68);
	if (!(count > 0 && count <= 16) || !AValid(guest, base, 0xC0ull * count))
		return found;
	std::vector<uint8_t> groups;
	if (!ReadInto(guest, base, 0xC0ull * count, groups))
		return found;
	std::unordered_set<uint32_t> seen;
	for (int32_t job = 0; job < count; ++job)
	{
		for (uint32_t index = 0; index < 16; ++index)
		{
			const uint32_t offset = job * 0xC0 + index * 0xC;
			const uint32_t head = base + offset;
			uint32_t node = Be32(groups.data() + offset + 4);
			const int32_t size = static_cast<int32_t>(Be32(groups.data() + offset + 8));
			if (size <= 0)
				continue;
			uint32_t steps = 0;
			while (node && node != head && steps < kMaxProcs && AValid(guest, node, 12))
			{
				uint8_t raw[8];
				if (!guest.Read(node + 4, raw, 8))
					break;
				const uint32_t link = Be32(raw), proc = Be32(raw + 4);
				if (!seen.count(proc) && AValid(guest, proc, 0x100))
				{
					seen.insert(proc);
					found.push_back(proc);
				}
				node = link;
				++steps;
			}
			if (found.size() >= kMaxProcs)
				return found;
		}
	}
	return found;
}

uint32_t Follow(const Guest& guest, uint32_t actor, const std::vector<uint32_t>& path)
{
	uint32_t at = actor;
	for (uint32_t offset : path)
	{
		const uint32_t target = AValid(guest, at + offset) ? guest.U32(at + offset) : 0;
		if (!AValid(guest, target, 0x40))
			return 0;
		at = target;
	}
	return IsBody(guest, at) ? at : 0;
}
}

std::vector<ActorRow> ScanActors(const Guest& guest, uint32_t procManager, uint32_t matrixOffset,
	const std::vector<uint32_t>& hashPath, const BodyPaths& bodyPaths)
{
	std::vector<ActorRow> rows;
	for (uint32_t address : Procs(guest, procManager))
	{
		if (!AValid(guest, address + matrixOffset, 48) || !AValid(guest, address + 0xE8))
			continue;
		uint8_t raw[48];
		if (!guest.Read(address + matrixOffset, raw, 48))
			continue;
		double values[12];
		for (int i = 0; i < 12; ++i)
			values[i] = BeF(raw + 4 * i);
		if (!MatrixOk(values))
			continue;
		ActorRow row;
		row.address = address;
		row.position[0] = static_cast<float>(values[3]);
		row.position[1] = static_cast<float>(values[7]);
		row.position[2] = static_cast<float>(values[11]);
		row.vtable = guest.U32(address + 0xE8);
		row.name = ReadName(guest, address);
		if (hashPath.size() == 1)
		{
			if (AValid(guest, address + hashPath[0]))
			{
				row.hash = guest.U32(address + hashPath[0]);
				row.hasHash = true;
			}
		}
		else if (hashPath.size() == 2)
		{
			const uint32_t target = AValid(guest, address + hashPath[0]) ? guest.U32(address + hashPath[0]) : 0;
			if (AValid(guest, target + hashPath[1]))
			{
				row.hash = guest.U32(target + hashPath[1]);
				row.hasHash = true;
			}
		}
		const auto paths = bodyPaths.find(row.vtable);
		if (paths != bodyPaths.end())
			for (const auto& path : paths->second)
			{
				const uint32_t body = Follow(guest, address, path);
				if (body && std::find(row.bodies.begin(), row.bodies.end(), body) == row.bodies.end())
					row.bodies.push_back(body);
			}
		rows.push_back(std::move(row));
	}
	return rows;
}

// ---------------------------------------------------------------------------- botw.actors.shape_lines / shape_fill
namespace
{
struct Frame
{
	double c[3][3];   // columns
	double t[3];

	void Apply(const double p[3], double out[3]) const
	{
		for (int i = 0; i < 3; ++i)
			out[i] = c[0][i] * p[0] + c[1][i] * p[1] + c[2][i] * p[2] + t[i];
	}
};

bool Sane(std::initializer_list<double> values, double top = 200.0)
{
	for (double v : values)
		if (!std::isfinite(v) || std::fabs(v) >= top)
			return false;
	return true;
}

uint32_t ShapeColor(int kind)
{
	switch (kind)
	{
	case 0: return 0xFFD9D95F;
	case 1: return 0xFFD9B35F;
	case 3: return 0xFFD97F5F;
	case 4: return 0xFF6FCF7F;
	case 5: return 0xFFC77FD9;
	default: return 0xFF9AA5B4;
	}
}

void Put(std::vector<float>& out, const double p[3])
{
	out.push_back(static_cast<float>(p[0]));
	out.push_back(static_cast<float>(p[1]));
	out.push_back(static_cast<float>(p[2]));
}

uint32_t Ring(const Frame& f, const double centre[3], const double u[3], const double v[3], double radius,
	std::vector<float>& out, int segments = 8)
{
	for (int i = 0; i < segments; ++i)
		for (int k : {i, i + 1})
		{
			const double a = 2 * kPi * k / segments;
			const double local[3] = {centre[0] + (u[0] * std::cos(a) + v[0] * std::sin(a)) * radius,
				centre[1] + (u[1] * std::cos(a) + v[1] * std::sin(a)) * radius,
				centre[2] + (u[2] * std::cos(a) + v[2] * std::sin(a)) * radius};
			double world[3];
			f.Apply(local, world);
			Put(out, world);
		}
	return segments;
}

void Perpendicular(double x, double y, double z, double d[3], double u[3], double v[3])
{
	double length = std::sqrt(x * x + y * y + z * z);
	if (length == 0.0)
		length = 1.0;
	d[0] = x / length, d[1] = y / length, d[2] = z / length;
	const double helper[3] = {std::fabs(d[0]) < 0.9 ? 1.0 : 0.0, std::fabs(d[0]) < 0.9 ? 0.0 : 1.0, 0.0};
	u[0] = d[1] * helper[2] - d[2] * helper[1];
	u[1] = d[2] * helper[0] - d[0] * helper[2];
	u[2] = d[0] * helper[1] - d[1] * helper[0];
	double ul = std::sqrt(u[0] * u[0] + u[1] * u[1] + u[2] * u[2]);
	if (ul == 0.0)
		ul = 1.0;
	u[0] /= ul, u[1] /= ul, u[2] /= ul;
	v[0] = d[1] * u[2] - d[2] * u[1];
	v[1] = d[2] * u[0] - d[0] * u[2];
	v[2] = d[0] * u[1] - d[1] * u[0];
}

void QuatColumns(double x, double y, double z, double w, double c[3][3])
{
	const double m[3][3] = {{1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)},
		{2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)},
		{2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)}};
	std::memcpy(c, m, sizeof(m));
}

Frame Compose(const Frame& f, const double local[3][3], const double offset[3])
{
	Frame out;
	for (int j = 0; j < 3; ++j)
		for (int i = 0; i < 3; ++i)
			out.c[j][i] = f.c[0][i] * local[j][0] + f.c[1][i] * local[j][1] + f.c[2][i] * local[j][2];
	f.Apply(offset, out.t);
	return out;
}

const int kCorners[8][3] = {{-1, -1, -1}, {1, -1, -1}, {1, -1, 1}, {-1, -1, 1}, {-1, 1, -1}, {1, 1, -1}, {1, 1, 1},
	{-1, 1, 1}};

void Corners(const Frame& f, const double centre[3], const double half[3], double out[8][3])
{
	for (int k = 0; k < 8; ++k)
	{
		const double local[3] = {centre[0] + kCorners[k][0] * half[0], centre[1] + kCorners[k][1] * half[1],
			centre[2] + kCorners[k][2] * half[2]};
		f.Apply(local, out[k]);
	}
}

struct ShapeHead
{
	int kind;
	double f[16];
	uint32_t word18, word1C;
};

bool ReadShape(const Guest& guest, uint32_t shape, ShapeHead& head)
{
	if (!AValid(guest, shape, 0x50))
		return false;
	uint8_t data[0x50];
	if (!guest.Read(shape, data, sizeof(data)))
		return false;
	head.kind = data[8];
	for (int i = 0; i < 16; ++i)
		head.f[i] = BeF(data + 0x10 + 4 * i);
	head.word18 = Be32(data + 0x18);
	head.word1C = Be32(data + 0x1C);
	return true;
}

void Lines(const Guest& guest, uint32_t shape, const Frame& f, ShapeDraw& out, int depth)
{
	ShapeHead h;
	if (depth > 6 || !ReadShape(guest, shape, h))
		return;
	const double* fl = h.f;
	const int kind = h.kind;
	auto count = [&](int k, uint32_t n) {
		out.kinds[k] += n;
		out.colors.insert(out.colors.end(), n, ShapeColor(k));
	};
	if (kind == 0 || kind == 4 || kind == 1)
	{
		const double radius = kind == 1 ? fl[1] : fl[0];
		double a[3] = {0, 0, 0}, b[3] = {0, 0, 0};
		if (kind != 0)
			for (int i = 0; i < 3; ++i)
				a[i] = fl[4 + i], b[i] = fl[8 + i];
		if (!Sane({radius, a[0], a[1], a[2], b[0], b[1], b[2]}) || radius <= 0)
			return;
		uint32_t n = 0;
		if (kind == 0)
		{
			const double axes[3][2][3] = {{{1, 0, 0}, {0, 1, 0}}, {{1, 0, 0}, {0, 0, 1}}, {{0, 1, 0}, {0, 0, 1}}};
			for (const auto& axis : axes)
				n += Ring(f, a, axis[0], axis[1], radius, out.lines);
		}
		else
		{
			double dir[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]};
			if (dir[0] == 0 && dir[1] == 0 && dir[2] == 0)
				dir[1] = 1;
			double d[3], u[3], v[3];
			Perpendicular(dir[0], dir[1], dir[2], d, u, v);
			n += Ring(f, a, u, v, radius, out.lines);
			n += Ring(f, b, u, v, radius, out.lines);
			const int signs[4][2] = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}};
			for (const auto& s : signs)
			{
				double pa[3], pb[3], wa[3], wb[3];
				for (int i = 0; i < 3; ++i)
				{
					const double offset = (u[i] * s[0] + v[i] * s[1]) * radius;
					pa[i] = a[i] + offset;
					pb[i] = b[i] + offset;
				}
				f.Apply(pa, wa);
				f.Apply(pb, wb);
				Put(out.lines, wa);
				Put(out.lines, wb);
				n += 1;
			}
			if (kind == 4)
				for (int e = 0; e < 2; ++e)
				{
					const double* end = e == 0 ? a : b;
					const double sign = e == 0 ? -1.0 : 1.0;
					const double ds[3] = {d[0] * sign, d[1] * sign, d[2] * sign};
					n += Ring(f, end, u, ds, radius, out.lines, 6);
					n += Ring(f, end, v, ds, radius, out.lines, 6);
				}
		}
		count(kind, n);
	}
	else if (kind == 3 || kind == 5)
	{
		const double half[3] = {fl[4], fl[5], fl[6]};
		const double centre[3] = {kind == 5 ? fl[8] : 0.0, kind == 5 ? fl[9] : 0.0, kind == 5 ? fl[10] : 0.0};
		if (!Sane({half[0], half[1], half[2], centre[0], centre[1], centre[2]}) || std::min({half[0], half[1], half[2]}) < 0)
			return;
		double corners[8][3];
		Corners(f, centre, half, corners);
		const int edges[12][2] = {{0, 1}, {1, 2}, {2, 3}, {3, 0}, {4, 5}, {5, 6}, {6, 7}, {7, 4}, {0, 4}, {1, 5}, {2, 6},
			{3, 7}};
		for (const auto& e : edges)
		{
			Put(out.lines, corners[e[0]]);
			Put(out.lines, corners[e[1]]);
		}
		count(kind, 12);
	}
	else if (kind == 8)
	{
		const uint32_t children = h.word18;
		const int32_t n = static_cast<int32_t>(h.word1C);
		std::vector<uint8_t> table;
		if (n > 0 && n <= 64 && AValid(guest, children, 16ull * n) && ReadInto(guest, children, 16ull * n, table))
			for (int32_t i = 0; i < n; ++i)
				Lines(guest, Be32(table.data() + 16 * i), f, out, depth + 1);
	}
	else if (kind == 10 || kind == 11)
	{
		const double offset[3] = {fl[4], fl[5], fl[6]};
		if (!Sane({offset[0], offset[1], offset[2]}))
			return;
		double local[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
		if (kind == 11)
		{
			if (!Sane({fl[8], fl[9], fl[10], fl[11]}, 2.0))
				return;
			QuatColumns(fl[8], fl[9], fl[10], fl[11], local);
		}
		Lines(guest, h.word18, Compose(f, local, offset), out, depth + 1);
	}
	else
	{
		for (int axis = 0; axis < 3; ++axis)
		{
			double a[3] = {f.t[0], f.t[1], f.t[2]}, b[3] = {f.t[0], f.t[1], f.t[2]};
			a[axis] -= 0.3;
			b[axis] += 0.3;
			Put(out.lines, a);
			Put(out.lines, b);
		}
		count(-1, 3);
	}
}

void SphereFill(const Frame& f, const double centre[3], double radius, std::vector<float>& out, int rings = 5,
	int segments = 10)
{
	auto point = [&](int i, int j, double w[3]) {
		const double theta = kPi * i / rings, phi = 2 * kPi * j / segments;
		const double local[3] = {centre[0] + radius * std::sin(theta) * std::cos(phi), centre[1] + radius * std::cos(theta),
			centre[2] + radius * std::sin(theta) * std::sin(phi)};
		f.Apply(local, w);
	};
	for (int i = 0; i < rings; ++i)
		for (int j = 0; j < segments; ++j)
		{
			double a[3], b[3], c[3], d[3];
			point(i, j, a), point(i + 1, j, b), point(i + 1, j + 1, c), point(i, j + 1, d);
			Put(out, a), Put(out, b), Put(out, c), Put(out, a), Put(out, c), Put(out, d);
		}
}

void TubeFill(const Frame& f, const double a[3], const double b[3], double radius, std::vector<float>& out,
	bool caps, int segments = 10)
{
	double dir[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]};
	if (dir[0] == 0 && dir[1] == 0 && dir[2] == 0)
		dir[1] = 1;
	double d[3], u[3], v[3];
	Perpendicular(dir[0], dir[1], dir[2], d, u, v);
	auto rim = [&](const double end[3], int k, double w[3]) {
		const double angle = 2 * kPi * k / segments;
		const double local[3] = {end[0] + (u[0] * std::cos(angle) + v[0] * std::sin(angle)) * radius,
			end[1] + (u[1] * std::cos(angle) + v[1] * std::sin(angle)) * radius,
			end[2] + (u[2] * std::cos(angle) + v[2] * std::sin(angle)) * radius};
		f.Apply(local, w);
	};
	double ca[3], cb[3];
	f.Apply(a, ca);
	f.Apply(b, cb);
	for (int k = 0; k < segments; ++k)
	{
		double p[3], q[3], r[3], t[3];
		rim(a, k, p), rim(a, k + 1, q), rim(b, k + 1, r), rim(b, k, t);
		Put(out, p), Put(out, q), Put(out, r), Put(out, p), Put(out, r), Put(out, t);
		if (caps)
			Put(out, ca), Put(out, p), Put(out, q), Put(out, cb), Put(out, t), Put(out, r);
	}
}

void Fill(const Guest& guest, uint32_t shape, const Frame& f, std::vector<float>& out, int depth)
{
	ShapeHead h;
	if (depth > 6 || !ReadShape(guest, shape, h))
		return;
	const double* fl = h.f;
	const int kind = h.kind;
	if (kind == 0)
	{
		const double zero[3] = {0, 0, 0};
		if (Sane({fl[0]}) && fl[0] > 0)
			SphereFill(f, zero, fl[0], out);
	}
	else if (kind == 1 || kind == 4)
	{
		const double radius = kind == 1 ? fl[1] : fl[0];
		const double a[3] = {fl[4], fl[5], fl[6]}, b[3] = {fl[8], fl[9], fl[10]};
		if (!Sane({radius, a[0], a[1], a[2], b[0], b[1], b[2]}) || radius <= 0)
			return;
		TubeFill(f, a, b, radius, out, kind == 1);
		if (kind == 4)
		{
			SphereFill(f, a, radius, out, 4, 8);
			SphereFill(f, b, radius, out, 4, 8);
		}
	}
	else if (kind == 3 || kind == 5)
	{
		const double half[3] = {fl[4], fl[5], fl[6]};
		const double centre[3] = {kind == 5 ? fl[8] : 0.0, kind == 5 ? fl[9] : 0.0, kind == 5 ? fl[10] : 0.0};
		if (!Sane({half[0], half[1], half[2], centre[0], centre[1], centre[2]}) || std::min({half[0], half[1], half[2]}) < 0)
			return;
		double corners[8][3];
		Corners(f, centre, half, corners);
		const int faces[6][4] = {{0, 1, 2, 3}, {4, 5, 6, 7}, {0, 1, 5, 4}, {1, 2, 6, 5}, {2, 3, 7, 6}, {3, 0, 4, 7}};
		for (const auto& face : faces)
		{
			const double* p = corners[face[0]];
			const double* q = corners[face[1]];
			const double* r = corners[face[2]];
			const double* t = corners[face[3]];
			Put(out, p), Put(out, q), Put(out, r), Put(out, p), Put(out, r), Put(out, t);
		}
	}
	else if (kind == 8)
	{
		const int32_t n = static_cast<int32_t>(h.word1C);
		std::vector<uint8_t> table;
		if (n > 0 && n <= 64 && AValid(guest, h.word18, 16ull * n) && ReadInto(guest, h.word18, 16ull * n, table))
			for (int32_t i = 0; i < n; ++i)
				Fill(guest, Be32(table.data() + 16 * i), f, out, depth + 1);
	}
	else if (kind == 10 || kind == 11)
	{
		const double offset[3] = {fl[4], fl[5], fl[6]};
		if (!Sane({offset[0], offset[1], offset[2]}))
			return;
		double local[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
		if (kind == 11)
		{
			if (!Sane({fl[8], fl[9], fl[10], fl[11]}, 2.0))
				return;
			QuatColumns(fl[8], fl[9], fl[10], fl[11], local);
		}
		Fill(guest, h.word18, Compose(f, local, offset), out, depth + 1);
	}
}
}

void HavokShape(const Guest& guest, uint32_t shape, const double columns[9], const double translation[3], bool fill,
	ShapeDraw& out)
{
	Frame f;
	for (int j = 0; j < 3; ++j)
		for (int i = 0; i < 3; ++i)
			f.c[j][i] = columns[3 * j + i];
	for (int i = 0; i < 3; ++i)
		f.t[i] = translation[i];
	Lines(guest, shape, f, out, 0);
	if (fill)
		Fill(guest, shape, f, out.triangles, 0);
}
}
