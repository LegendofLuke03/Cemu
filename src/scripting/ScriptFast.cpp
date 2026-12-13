#include "scripting/ScriptFast.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <unordered_set>

// Mirrors scripts/botw/prompttriggers.py (shape_lines, shape_triangles, arc, Sight, segment_hits) point for point,
// so the drawing is the same with or without these natives.
namespace ScriptFast
{
namespace
{
constexpr double kPi = 3.14159265358979323846;

using Point = std::array<double, 3>;

void Apply(const double* m, const Point& p, std::vector<float>& out)
{
	out.push_back(static_cast<float>(m[0] * p[0] + m[1] * p[1] + m[2] * p[2] + m[3]));
	out.push_back(static_cast<float>(m[4] * p[0] + m[5] * p[1] + m[6] * p[2] + m[7]));
	out.push_back(static_cast<float>(m[8] * p[0] + m[9] * p[1] + m[10] * p[2] + m[11]));
}

uint32_t Polyline(const double* m, const std::vector<Point>& points, std::vector<float>& out)
{
	if (points.size() < 2)
		return 0;
	for (size_t i = 0; i + 1 < points.size(); ++i)
	{
		Apply(m, points[i], out);
		Apply(m, points[i + 1], out);
	}
	return static_cast<uint32_t>(points.size() - 1);
}

// A horizontal arc around +Z from -angle to +angle (prompttriggers.arc).
std::vector<Point> Arc(double radius, double y, double angle, int segments = 16)
{
	const double span = std::min(angle, kPi);
	const int steps = std::max(2, static_cast<int>(segments * span / kPi) + 1);
	std::vector<Point> points;
	points.reserve(steps + 1);
	for (int k = 0; k <= steps; ++k)
	{
		const double a = -span + 2 * span * k / steps;
		points.push_back({radius * std::sin(a), y, radius * std::cos(a)});
	}
	return points;
}

void Band(const std::vector<Point>& a, const std::vector<Point>& b, std::vector<Point>& out)
{
	for (size_t k = 0; k + 1 < a.size(); ++k)
	{
		const Point &p = a[k], &q = a[k + 1], &r = b[k], &s = b[k + 1];
		out.insert(out.end(), {p, q, s, p, s, r});
	}
}

void Cap(const std::vector<Point>& ring, std::vector<Point>& out)
{
	const Point centre{0.0, ring[0][1], 0.0};
	for (size_t k = 0; k + 1 < ring.size(); ++k)
		out.insert(out.end(), {centre, ring[k], ring[k + 1]});
}

uint32_t Triangles(const double* m, const std::vector<Point>& points, std::vector<float>& out)
{
	for (const auto& p : points)
		Apply(m, p, out);
	return static_cast<uint32_t>(points.size() / 3);
}

void BoxCorners(const double* p, Point corners[8])
{
	int i = 0;
	for (double x : {p[0], p[3]})
		for (double y : {p[1], p[4]})
			for (double z : {p[2], p[5]})
				corners[i++] = {x, y, z};
}
}

uint32_t ShapeLines(const Shape& shape, std::vector<float>& out)
{
	const double* m = shape.m;
	const double* p = shape.p;
	uint32_t count = 0;
	if (shape.kind == ShapeKind::Sphere)
	{
		const double r = p[0];
		for (int axis = 0; axis < 3; ++axis)
		{
			std::vector<Point> ring;
			for (int k = 0; k < 25; ++k)
			{
				const double a = 2 * kPi * k / 24;
				const double c = r * std::cos(a), s = r * std::sin(a);
				ring.push_back(axis == 0 ? Point{c, s, 0.0} : axis == 1 ? Point{c, 0.0, s} : Point{0.0, c, s});
			}
			count += Polyline(m, ring, out);
		}
		return count;
	}
	if (shape.kind == ShapeKind::Box)
	{
		Point c[8];
		BoxCorners(p, c);
		static const int edges[12][2] = {{0, 1}, {2, 3}, {4, 5}, {6, 7}, {0, 2}, {1, 3}, {4, 6}, {5, 7}, {0, 4}, {1, 5},
										 {2, 6}, {3, 7}};
		for (const auto& e : edges)
		{
			Apply(m, c[e[0]], out);
			Apply(m, c[e[1]], out);
		}
		return 12;
	}
	const double r = p[0], angle = p[1], bottom = p[2], top = p[3];
	const double cylinder = shape.kind == ShapeKind::CylinderFan ? p[4] : 0.0;
	if (shape.kind == ShapeKind::CylinderFan && cylinder > 0.0)
	{
		for (double y : {bottom, top})
			count += Polyline(m, Arc(cylinder, y, kPi, 12), out);
		for (int k = 0; k < 4; ++k)
		{
			const double a = kPi * k / 2;
			const double x = cylinder * std::sin(a), z = cylinder * std::cos(a);
			count += Polyline(m, {{x, bottom, z}, {x, top, z}}, out);
		}
	}
	for (double y : {bottom, top})
	{
		const auto points = Arc(r, y, angle);
		count += Polyline(m, points, out);
		if (angle < kPi)
			count += Polyline(m, {points.back(), {0.0, y, 0.0}, points.front()}, out);
	}
	std::vector<double> sides;
	if (angle < kPi)
		sides = {-std::min(angle, kPi), std::min(angle, kPi)};
	else
		sides = {0.0, kPi / 2, kPi, -kPi / 2};
	for (double a : sides)
	{
		const double x = r * std::sin(a), z = r * std::cos(a);
		count += Polyline(m, {{x, bottom, z}, {x, top, z}}, out);
	}
	count += Polyline(m, {{0.0, bottom, 0.0}, {0.0, top, 0.0}}, out);
	return count;
}

uint32_t ShapeTriangles(const Shape& shape, std::vector<float>& out)
{
	const double* m = shape.m;
	const double* p = shape.p;
	std::vector<Point> found;
	if (shape.kind == ShapeKind::Sphere)
	{
		const double r = p[0];
		std::vector<std::vector<Point>> rings;
		for (int i = 0; i < 9; ++i)
		{
			const double t = kPi * i / 8;
			const double y = r * std::cos(t), rr = r * std::sin(t);
			std::vector<Point> ring;
			for (int k = 0; k < 17; ++k)
				ring.push_back({rr * std::sin(2 * kPi * k / 16), y, rr * std::cos(2 * kPi * k / 16)});
			rings.push_back(std::move(ring));
		}
		for (size_t i = 0; i + 1 < rings.size(); ++i)
			Band(rings[i], rings[i + 1], found);
		return Triangles(m, found, out);
	}
	if (shape.kind == ShapeKind::Box)
	{
		Point c[8];
		BoxCorners(p, c);
		static const int faces[6][4] = {{0, 1, 3, 2}, {4, 6, 7, 5}, {0, 4, 5, 1}, {2, 3, 7, 6}, {0, 2, 6, 4}, {1, 5, 7, 3}};
		for (const auto& f : faces)
			found.insert(found.end(), {c[f[0]], c[f[1]], c[f[2]], c[f[0]], c[f[2]], c[f[3]]});
		return Triangles(m, found, out);
	}
	const double r = p[0], angle = p[1], bottom = p[2], top = p[3];
	const double cylinder = shape.kind == ShapeKind::CylinderFan ? p[4] : 0.0;
	if (shape.kind == ShapeKind::CylinderFan && cylinder > 0.0)
	{
		const auto low = Arc(cylinder, bottom, kPi, 12), high = Arc(cylinder, top, kPi, 12);
		Band(low, high, found);
		Cap(low, found);
		Cap(high, found);
	}
	const auto low = Arc(r, bottom, angle), high = Arc(r, top, angle);
	Band(low, high, found);
	Cap(low, found);
	Cap(high, found);
	if (angle < kPi)
	{
		for (const size_t edge : {size_t{0}, low.size() - 1})
		{
			const Point& a = low[edge];
			const Point& b = high[edge];
			found.insert(found.end(), {Point{0.0, bottom, 0.0}, a, b, Point{0.0, bottom, 0.0}, b, Point{0.0, top, 0.0}});
		}
	}
	return Triangles(m, found, out);
}

// ---------------------------------------------------------------------------------------- triangle index
TriangleIndex::TriangleIndex(float cell) : m_cell(cell > 0.0f ? cell : 16.0f) {}

void TriangleIndex::Set(int64_t id, const float* values, size_t triangleCount)
{
	auto set = std::make_unique<Set_>();
	set->values.assign(values, values + triangleCount * 9);
	for (uint32_t t = 0; t < triangleCount; ++t)
	{
		const float* v = values + 9 * t;
		const float minX = std::min({v[0], v[3], v[6]}), maxX = std::max({v[0], v[3], v[6]});
		const float minZ = std::min({v[2], v[5], v[8]}), maxZ = std::max({v[2], v[5], v[8]});
		if (!std::isfinite(minX) || !std::isfinite(maxX) || !std::isfinite(minZ) || !std::isfinite(maxZ))
			continue;
		const int64_t x0 = static_cast<int64_t>(std::floor(minX / m_cell)), x1 = static_cast<int64_t>(std::floor(maxX / m_cell));
		const int64_t z0 = static_cast<int64_t>(std::floor(minZ / m_cell)), z1 = static_cast<int64_t>(std::floor(maxZ / m_cell));
		if (x1 - x0 > 512 || z1 - z0 > 512)      // over 8 km across: not map collision, skipped
			continue;
		for (int64_t x = x0; x <= x1; ++x)
			for (int64_t z = z0; z <= z1; ++z)
				set->cells[CellKey(x, z)].push_back(9 * t);
	}
	m_sets[id] = std::move(set);
}

void TriangleIndex::Drop(int64_t id)
{
	m_sets.erase(id);
}

size_t TriangleIndex::Count(int64_t id) const
{
	const auto found = m_sets.find(id);
	return found == m_sets.end() ? 0 : found->second->values.size() / 9;
}

namespace
{
// Moller-Trumbore (prompttriggers.segment_hits): the triangle at v crosses a + t d for 0.002 < t < 0.998.
bool SegmentHits(const double a[3], const double d[3], const float* v)
{
	const double v0x = v[0], v0y = v[1], v0z = v[2];
	const double e1x = v[3] - v0x, e1y = v[4] - v0y, e1z = v[5] - v0z;
	const double e2x = v[6] - v0x, e2y = v[7] - v0y, e2z = v[8] - v0z;
	const double px = d[1] * e2z - d[2] * e2y, py = d[2] * e2x - d[0] * e2z, pz = d[0] * e2y - d[1] * e2x;
	const double det = e1x * px + e1y * py + e1z * pz;
	if (det > -1e-9 && det < 1e-9)
		return false;
	const double inv = 1.0 / det;
	const double sx = a[0] - v0x, sy = a[1] - v0y, sz = a[2] - v0z;
	const double u = (sx * px + sy * py + sz * pz) * inv;
	if (u < 0.0 || u > 1.0)
		return false;
	const double qx = sy * e1z - sz * e1y, qy = sz * e1x - sx * e1z, qz = sx * e1y - sy * e1x;
	const double w = (d[0] * qx + d[1] * qy + d[2] * qz) * inv;
	if (w < 0.0 || u + w > 1.0)
		return false;
	const double t = (e2x * qx + e2y * qy + e2z * qz) * inv;
	return t > 0.002 && t < 0.998;
}
}

bool TriangleIndex::Hits(const double a[3], const double b[3]) const
{
	const double d[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]};
	const double length = std::hypot(d[0], d[2]);
	const int steps = std::max(1, static_cast<int>(length / (m_cell * 0.5)) + 1);
	std::vector<int64_t> cells;
	for (int i = 0; i <= steps; ++i)
	{
		const int64_t key = CellKey(static_cast<int64_t>(std::floor((a[0] + d[0] * i / steps) / m_cell)),
									static_cast<int64_t>(std::floor((a[2] + d[2] * i / steps) / m_cell)));
		if (std::find(cells.begin(), cells.end(), key) == cells.end())
			cells.push_back(key);
	}
	for (const auto& [id, set] : m_sets)
	{
		std::unordered_set<uint32_t> seen;
		for (const int64_t key : cells)
		{
			const auto found = set->cells.find(key);
			if (found == set->cells.end())
				continue;
			for (const uint32_t start : found->second)
			{
				if (!seen.insert(start).second)
					continue;
				if (SegmentHits(a, d, set->values.data() + start))
					return true;
			}
		}
	}
	return false;
}
}
