#pragma once

#include <cstdint>
#include <memory>
#include <unordered_map>
#include <vector>

// Time-critical helpers for scripts (cemu.fast): plain math over float arrays, no Python and no guest memory, so they
// can be tested on their own. Scripting.cpp wraps them as natives; scripts keep a Python fallback for older builds.
namespace ScriptFast
{
// An attention area check's shape (botw.prompttriggers): kind, its 3x4 matrix (sead rows, translation last) and
// its sizes in that frame.
enum class ShapeKind : int
{
	Sphere = 0,   // radius
	Box = 1,      // low x y z, high x y z
	Fan = 2,      // radius, angle, bottom, top
	CylinderFan = 3, // radius, angle, bottom, top, cylinder
};

struct Shape
{
	ShapeKind kind = ShapeKind::Sphere;
	double m[12]{};
	double p[7]{};
};

// Line segments (6 floats each) of the shape's outline, appended to out; returns how many.
uint32_t ShapeLines(const Shape& shape, std::vector<float>& out);
// Triangles (9 floats each) of the shape's surface, appended to out; returns how many.
uint32_t ShapeTriangles(const Shape& shape, std::vector<float>& out);

// Triangle sets indexed in square cells on X / Z, tested against segments (line of sight). Each set has an id
// (one decoded collision body); setting an id again replaces its triangles.
class TriangleIndex
{
public:
	explicit TriangleIndex(float cell);
	void Set(int64_t id, const float* values, size_t triangleCount);
	void Drop(int64_t id);
	size_t Count(int64_t id) const;
	// True when a triangle crosses the segment a-b (both ends excluded, as botw.prompttriggers.segment_hits).
	bool Hits(const double a[3], const double b[3]) const;

private:
	struct Set_
	{
		std::vector<float> values;
		std::unordered_map<int64_t, std::vector<uint32_t>> cells;
	};
	int64_t CellKey(int64_t x, int64_t z) const { return (x << 32) ^ (z & 0xFFFFFFFF); }
	float m_cell;
	std::unordered_map<int64_t, std::unique_ptr<Set_>> m_sets;
};
}
