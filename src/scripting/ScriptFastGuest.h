#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

// Time-critical BotW readers for scripts (cemu.fast): loops over guest memory that were too slow in Python. Each
// mirrors a Python function exactly (named below) and reads through Guest, so it can be tested without Cemu.
namespace ScriptFast
{
class Guest
{
public:
	virtual ~Guest() = default;
	virtual bool Accessible(uint32_t address, size_t size) const = 0;
	virtual bool Read(uint32_t address, void* out, size_t size) const = 0;

	uint32_t U32(uint32_t address) const;      // 0 when unreadable
	uint8_t U8(uint32_t address) const;
	float F32(uint32_t address) const;         // NaN when unreadable
};

// botw.livecollision.mesh_triangles: an hkpBvCompressedMeshShape's triangles (9 floats each) placed by columns
// (3 columns of 3) and translation, and with materials each triangle's material word. False when the tree is not
// readable (nothing added).
bool MeshTriangles(const Guest& guest, uint32_t shape, const double columns[9], const double translation[3],
	bool materials, std::vector<float>& out, std::vector<uint32_t>& words);

// botw.actors.procs / refresh: every actor of BaseProcMgr's lists whose matrix is sane, with its name, HashId (via
// hashPath, one or two offsets; none when empty) and its rigid bodies (by the paths found for its vtable).
struct ActorRow
{
	uint32_t address = 0, vtable = 0, hash = 0;
	bool hasHash = false;
	float position[3]{};
	std::string name;
	std::vector<uint32_t> bodies;
};
using BodyPaths = std::map<uint32_t, std::vector<std::vector<uint32_t>>>;
std::vector<ActorRow> ScanActors(const Guest& guest, uint32_t procManager, uint32_t matrixOffset,
	const std::vector<uint32_t>& hashPath, const BodyPaths& bodyPaths);

// botw.actors.shape_lines / shape_fill: a Havok shape's outline (6 floats a line, with its kind's colour) and, with
// fill, its triangles, in world space. kinds: lines per hkcdShapeType (-1 for the small cross of other kinds).
struct ShapeDraw
{
	std::vector<float> lines, triangles;
	std::vector<uint32_t> colors;
	std::map<int, uint32_t> kinds;
};
void HavokShape(const Guest& guest, uint32_t shape, const double columns[9], const double translation[3], bool fill,
	ShapeDraw& out);
}
