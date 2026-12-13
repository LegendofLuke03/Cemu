#include "scripting/MeshProjector.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <memory>
#include <thread>

namespace Scripting
{
std::vector<MeshBounds> ChunkBounds(const float* positions, size_t primitives, size_t verticesPerPrimitive)
{
	std::vector<MeshBounds> chunks;
	chunks.reserve((primitives + kMeshChunk - 1) / kMeshChunk);
	for (size_t first = 0; first < primitives; first += kMeshChunk)
	{
		const size_t end = std::min(primitives, first + kMeshChunk) * verticesPerPrimitive;
		float low[3] = {INFINITY, INFINITY, INFINITY}, high[3] = {-INFINITY, -INFINITY, -INFINITY};
		for (size_t vertex = first * verticesPerPrimitive; vertex < end; ++vertex)
			for (size_t k = 0; k < 3; ++k)
			{
				low[k] = std::min(low[k], positions[vertex * 3 + k]);
				high[k] = std::max(high[k], positions[vertex * 3 + k]);
			}
		const float dx = high[0] - low[0], dy = high[1] - low[1], dz = high[2] - low[2];
		chunks.push_back({(low[0] + high[0]) * 0.5f, (low[1] + high[1]) * 0.5f, (low[2] + high[2]) * 0.5f,
			0.5f * std::sqrt(dx * dx + dy * dy + dz * dz)});
	}
	return chunks;
}
}

namespace MeshProjector
{
namespace
{
constexpr float kNear = 0.1f;               // the scripts' projections use 0.1 too: nothing near the camera is cut
constexpr size_t kOccluderBudget = 25000;   // occluder triangles rasterized a frame, nearest chunks first

struct ViewVertex
{
	float x, y, z; // view space; visible points have z < -kNear
};

uint32_t ScaleAlpha(uint32_t color, float opacity)
{
	const float alpha = static_cast<float>(color >> 24) * opacity;
	const uint32_t a = static_cast<uint32_t>(std::clamp(alpha, 0.0f, 255.0f) + 0.5f);
	return (a << 24) | (color & 0x00FFFFFFu);
}

struct Frame
{
	const Scripting::MeshState& state;
	Viewport viewport;

	ViewVertex ToView(const float* p) const
	{
		const float* m = state.view;
		return {m[0] * p[0] + m[1] * p[1] + m[2] * p[2] + m[3],
			m[4] * p[0] + m[5] * p[1] + m[6] * p[2] + m[7],
			m[8] * p[0] + m[9] * p[1] + m[10] * p[2] + m[11]};
	}

	bool ToScreen(const ViewVertex& v, Point& out) const
	{
		const float* m = state.proj;
		const float cx = m[0] * v.x + m[1] * v.y + m[2] * v.z + m[3];
		const float cy = m[4] * v.x + m[5] * v.y + m[6] * v.z + m[7];
		const float cw = m[12] * v.x + m[13] * v.y + m[14] * v.z + m[15];
		if (!(cw > 1e-4f))
			return false;
		float nx = cx / cw, ny = cy / cw;
		if (state.flipY)
			ny = -ny;
		out.x = viewport.x + (nx + 1.0f) * 0.5f * viewport.width;
		out.y = viewport.y + (1.0f - ny) * 0.5f * viewport.height;
		return std::isfinite(out.x) && std::isfinite(out.y);
	}
};

// The camera's view frustum in view space: the four side planes of the projection (Gribb-Hartmann:
// row 3 +/- row 0 and row 1, normalised), the near plane and a draw distance along the view direction.
// Whole chunks of primitives outside it are skipped before any of their vertices is transformed.
struct Frustum
{
	float planes[4][4]{};
	size_t count = 0;

	explicit Frustum(const float* proj)
	{
		for (const int row : {0, 1})
			for (const float sign : {1.0f, -1.0f})
			{
				float plane[4];
				for (int k = 0; k < 4; ++k)
					plane[k] = proj[12 + k] + sign * proj[row * 4 + k];
				const float length = std::sqrt(plane[0] * plane[0] + plane[1] * plane[1] + plane[2] * plane[2]);
				if (!(length > 1e-6f) || !std::isfinite(length))
					continue;
				for (int k = 0; k < 4; ++k)
					planes[count][k] = plane[k] / length;
				++count;
			}
	}

	// False when the sphere (view-space centre) is wholly behind the camera, beyond maxDistance or
	// outside a side of the view.
	bool Visible(const ViewVertex& c, float radius, float maxDistance) const
	{
		if (c.z - radius > -kNear || -c.z - radius > maxDistance)
			return false;
		for (size_t i = 0; i < count; ++i)
			if (planes[i][0] * c.x + planes[i][1] * c.y + planes[i][2] * c.z + planes[i][3] < -radius)
				return false;
		return true;
	}
};

// Sutherland-Hodgman against the near plane z = -kNear; at most one extra vertex.
size_t ClipNear(const ViewVertex* input, size_t count, ViewVertex* output)
{
	size_t written = 0;
	for (size_t i = 0; i < count; ++i)
	{
		const ViewVertex& a = input[i];
		const ViewVertex& b = input[(i + 1) % count];
		const bool aIn = a.z <= -kNear, bIn = b.z <= -kNear;
		if (aIn)
			output[written++] = a;
		if (aIn != bIn)
		{
			const float t = (-kNear - a.z) / (b.z - a.z);
			output[written++] = {a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, -kNear};
		}
	}
	return written;
}

bool OutsideViewport(const ScreenPrimitive& p, const Viewport& v)
{
	float minX = p.p[0].x, maxX = minX, minY = p.p[0].y, maxY = minY;
	for (uint8_t i = 1; i < p.count; ++i)
	{
		minX = std::min(minX, p.p[i].x);
		maxX = std::max(maxX, p.p[i].x);
		minY = std::min(minY, p.p[i].y);
		maxY = std::max(maxY, p.p[i].y);
	}
	return maxX < v.x || maxY < v.y || minX > v.x + v.width || minY > v.y + v.height;
}

// A small software depth buffer over the viewport, filled from the scene's occluder triangles. It
// stores the nearest 1/depth per cell (1/depth is affine in screen space, so it interpolates exactly).
class DepthBuffer
{
public:
	static constexpr int kWidth = 320, kHeight = 180;

	DepthBuffer(const Viewport& viewport) : m_viewport(viewport), m_inverse(kWidth * kHeight, 0.0f) {}

	void Add(const Point* p, const float* depth, size_t count)
	{
		for (size_t i = 1; i + 1 < count; ++i)                 // fan: (0, i, i + 1)
			Triangle(p[0], p[i], p[i + 1], 1.0f / depth[0], 1.0f / depth[i], 1.0f / depth[i + 1]);
	}

	// True when something in the buffer is clearly nearer than `depth` at this screen point.
	bool Hidden(Point p, float depth) const
	{
		const float gx = (p.x - m_viewport.x) / m_viewport.width * kWidth;
		const float gy = (p.y - m_viewport.y) / m_viewport.height * kHeight;
		const int x = static_cast<int>(gx), y = static_cast<int>(gy);
		if (gx < 0 || gy < 0 || x >= kWidth || y >= kHeight)
			return false;
		const float nearest = m_inverse[y * kWidth + x];
		if (nearest <= 0.0f)
			return false;
		return 1.0f / nearest < depth * 0.985f - 4.0f;        // slack: surfaces do not hide themselves
	}

private:
	void Triangle(Point a, Point b, Point c, float ia, float ib, float ic)
	{
		auto grid = [this](Point p) {
			return Point{(p.x - m_viewport.x) / m_viewport.width * kWidth, (p.y - m_viewport.y) / m_viewport.height * kHeight};
		};
		a = grid(a);
		b = grid(b);
		c = grid(c);
		const float area = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
		if (std::abs(area) < 1e-6f)
			return;
		const int x0 = std::max(0, static_cast<int>(std::floor(std::min({a.x, b.x, c.x}))));
		const int x1 = std::min(kWidth - 1, static_cast<int>(std::ceil(std::max({a.x, b.x, c.x}))));
		const int y0 = std::max(0, static_cast<int>(std::floor(std::min({a.y, b.y, c.y}))));
		const int y1 = std::min(kHeight - 1, static_cast<int>(std::ceil(std::max({a.y, b.y, c.y}))));
		for (int y = y0; y <= y1; ++y)
			for (int x = x0; x <= x1; ++x)
			{
				const float px = x + 0.5f, py = y + 0.5f;
				const float w0 = ((b.x - px) * (c.y - py) - (b.y - py) * (c.x - px)) / area;
				const float w1 = ((c.x - px) * (a.y - py) - (c.y - py) * (a.x - px)) / area;
				const float w2 = 1.0f - w0 - w1;
				if (w0 < 0 || w1 < 0 || w2 < 0)
					continue;
				float& cell = m_inverse[y * kWidth + x];
				cell = std::max(cell, w0 * ia + w1 * ib + w2 * ic);
			}
	}

	Viewport m_viewport;
	std::vector<float> m_inverse;
};

// Appends the nearest `limit` of these primitives (all of them if fewer) to output, far to near. Sorting the big
// primitives themselves cost ~18 ms for 150,000 in a dense place: their depths are sorted as 32-bit keys with their
// index (a radix sort, stable), and each primitive is copied once, straight into place.
void AppendNearest(const std::vector<const ScreenPrimitive*>& primitives, size_t limit,
	std::vector<ScreenPrimitive>& output)
{
	const size_t n = primitives.size();
	if (n == 0)
		return;
	static thread_local std::vector<uint64_t> s_keys, s_spare;
	s_keys.resize(n);
	for (size_t i = 0; i < n; ++i)
	{
		uint32_t bits;
		std::memcpy(&bits, &primitives[i]->depth, 4);
		bits = (bits & 0x80000000u) ? ~bits : (bits | 0x80000000u);     // ascending with the depth
		s_keys[i] = (uint64_t(bits) << 32) | uint32_t(i);
	}
	if (n > limit)                                   // the nearest `limit`
	{
		std::nth_element(s_keys.begin(), s_keys.begin() + static_cast<std::ptrdiff_t>(limit), s_keys.end());
		s_keys.resize(limit);
	}
	// far to near: descending keys, i.e. ascending ~key, radix by the key's four bytes
	for (auto& key : s_keys)
		key ^= 0xFFFFFFFF00000000ull;
	s_spare.resize(s_keys.size());
	for (int shift = 32; shift < 64; shift += 8)
	{
		size_t counts[257]{};
		for (uint64_t key : s_keys)
			counts[((key >> shift) & 0xFF) + 1]++;
		for (int b = 0; b < 256; ++b)
			counts[b + 1] += counts[b];
		for (uint64_t key : s_keys)
			s_spare[counts[(key >> shift) & 0xFF]++] = key;
		s_keys.swap(s_spare);
	}
	// The copy is scattered reads (the sort order is not memory order): split over a few threads when large.
	const size_t start = output.size(), count = s_keys.size();
	output.resize(start + count);
	const std::vector<uint64_t>& keys = s_keys;           // the workers must see this thread's keys
	ScreenPrimitive* into = output.data() + start;
	const auto copy = [&keys, &primitives, into](size_t from, size_t to) {
		for (size_t i = from; i < to; ++i)
			into[i] = *primitives[static_cast<uint32_t>(keys[i])];
	};
	const size_t threads = count < 20000 ? 1 : std::min<size_t>(4, std::max(1u, std::thread::hardware_concurrency()));
	if (threads <= 1)
		copy(0, count);
	else
	{
		std::vector<std::thread> pool;
		const size_t slice = (count + threads - 1) / threads;
		for (size_t t = 1; t < threads; ++t)
			pool.emplace_back(copy, t * slice, std::min(count, (t + 1) * slice));
		copy(0, std::min(count, slice));
		for (auto& thread : pool)
			thread.join();
	}
}
}

void SortMerged(std::vector<ScreenPrimitive>& primitives)
{
	std::stable_sort(primitives.begin(), primitives.end(), [](const ScreenPrimitive& a, const ScreenPrimitive& b) {
		if (a.onTop != b.onTop)
			return !a.onTop;
		const bool aLine = a.count == 2, bLine = b.count == 2;
		if (aLine != bLine)
			return !aLine;
		return a.depth > b.depth;
	});
}

bool Project(const Scripting::MeshScene& scene, const Viewport& viewport, const Budget& budget,
	std::vector<ScreenPrimitive>& output)
{
	const auto& state = scene.state;
	if (!state.enabled || viewport.width <= 0 || viewport.height <= 0)
		return false;
	const Frame frame{state, viewport};
	const float maxDistance = state.maxDistance > 0 ? state.maxDistance : INFINITY;
	// Occlusion: rasterize the occluder triangles, then drop primitives fully behind them.
	const Frustum frustum(state.proj);
	auto groupDistance = [&](const Scripting::MeshGroup& group) {
		return group.maxDistance > 0 ? group.maxDistance : maxDistance;
	};
	// Occluders only hide what is drawn: none is needed beyond the farthest group's draw distance.
	float reach = 0.0f;
	for (const auto& group : scene.groups)
		if (group)
			reach = std::max(reach, groupDistance(*group));
	if (state.occluderDistance > 0)
		reach = std::min(reach, state.occluderDistance);
	std::unique_ptr<DepthBuffer> depthBuffer;
	if (state.occlude && scene.occluder && !scene.occluder->positions.empty())
	{
		depthBuffer = std::make_unique<DepthBuffer>(viewport);
		const auto& tris = scene.occluder->positions;
		const auto& chunks = scene.occluder->chunks;
		const size_t triangles = tris.size() / 9;
		// The chunks in view, nearest first: at most kOccluderBudget triangles are rasterized a frame (the
		// nearest hide the most; the whole loaded ground can be two million triangles).
		static thread_local std::vector<std::pair<float, size_t>> s_visible;
		s_visible.clear();
		for (size_t chunk = 0; chunk < chunks.size(); ++chunk)
		{
			const auto& b = chunks[chunk];
			const float centre[3] = {b.x, b.y, b.z};
			const ViewVertex c = frame.ToView(centre);
			if (frustum.Visible(c, b.radius, reach))
				s_visible.emplace_back(-c.z - b.radius, chunk);
		}
		std::sort(s_visible.begin(), s_visible.end());
		size_t budget = kOccluderBudget;
		for (const auto& [nearest, chunk] : s_visible)
		{
			const size_t first = chunk * Scripting::kMeshChunk, end = std::min(triangles, first + Scripting::kMeshChunk);
			if (end - first > budget)
				break;
			budget -= end - first;
			for (size_t t = first; t < end; ++t)
			{
				const size_t i = t * 9;
				ViewVertex view[3], clipped[4];
				for (size_t k = 0; k < 3; ++k)
					view[k] = frame.ToView(&tris[i + k * 3]);
				if (-std::max({view[0].z, view[1].z, view[2].z}) > reach)   // wholly past the occluder distance
					continue;
				const size_t count = ClipNear(view, 3, clipped);
				if (count < 3)
					continue;
				Point screen[4];
				float depth[4];
				bool ok = true;
				for (size_t k = 0; k < count && ok; ++k)
				{
					ok = frame.ToScreen(clipped[k], screen[k]);
					depth[k] = -clipped[k].z;
				}
				if (ok)
					depthBuffer->Add(screen, depth, count);
			}
		}
	}
	// Every primitive in view is transformed, clipped and depth-tested on its own: the work is split into ranges
	// of whole chunks and run on several threads (a dense place can have a million primitives in reach), then each
	// pass (fills, lines) x (normal, on top) keeps its nearest within the budget, far to near.
	struct Work
	{
		const Scripting::MeshGroup* group;
		size_t begin, end, pass;
	};
	std::vector<Work> work;
	size_t total = 0;
	for (const bool onTop : {false, true})
		for (const bool lines : {false, true})
		{
			const size_t pass = (onTop ? 2 : 0) + (lines ? 1 : 0);
			for (const auto& group : scene.groups)
			{
				if (!group || group->lines != lines || group->onTop != onTop)
					continue;
				const size_t primitives = group->positions.size() / (3 * (lines ? 2 : 3));
				const size_t step = 16 * Scripting::kMeshChunk;
				for (size_t begin = 0; begin < primitives; begin += step)
					work.push_back({group.get(), begin, std::min(primitives, begin + step), pass});
				total += primitives;
			}
		}
	auto projectRange = [&](const Work& item, std::vector<ScreenPrimitive>& out) {
		const Scripting::MeshGroup& g = *item.group;
		const bool lines = g.lines, onTop = g.onTop;
		const size_t per = lines ? 2 : 3;
		const float opacity = g.opacity >= 0.0f ? g.opacity : lines ? state.lineOpacity : state.fillOpacity;
		const float thickness = g.thickness > 0.0f ? g.thickness : state.lineThickness;
		const float distance = groupDistance(g);
		const auto& chunks = g.chunks;
		for (size_t i = item.begin; i < item.end; ++i)
		{
			if (i % Scripting::kMeshChunk == 0 && i / Scripting::kMeshChunk < chunks.size())
			{
				const auto& b = chunks[i / Scripting::kMeshChunk];
				const float centre[3] = {b.x, b.y, b.z};
				if (!frustum.Visible(frame.ToView(centre), b.radius, distance))
				{
					i += Scripting::kMeshChunk - 1;
					continue;
				}
			}
			const uint32_t color = ScaleAlpha(g.colors[i], opacity);
			if ((color >> 24) == 0)
				continue;
			ViewVertex view[3], clipped[4];
			float depth = 0.0f;
			for (size_t k = 0; k < per; ++k)
			{
				view[k] = frame.ToView(&g.positions[(i * per + k) * 3]);
				depth += -view[k].z;
			}
			depth /= static_cast<float>(per);
			if (depth > distance)
				continue;
			size_t count;
			if (lines)
			{
				// Clip a segment: keep the visible part.
				const bool aIn = view[0].z <= -kNear, bIn = view[1].z <= -kNear;
				if (!aIn && !bIn)
					continue;
				clipped[0] = view[0];
				clipped[1] = view[1];
				if (aIn != bIn)
				{
					const ViewVertex& a = view[0];
					const ViewVertex& b = view[1];
					const float t = (-kNear - a.z) / (b.z - a.z);
					clipped[aIn ? 1 : 0] = {a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, -kNear};
				}
				count = 2;
			}
			else
				count = ClipNear(view, 3, clipped);
			if (count < 2)
				continue;
			ScreenPrimitive screen{};
			screen.count = static_cast<uint8_t>(count);
			screen.color = color;
			screen.depth = depth;
			screen.onTop = onTop;
			screen.lineThickness = thickness;
			bool ok = true;
			for (size_t k = 0; k < count && ok; ++k)
				ok = frame.ToScreen(clipped[k], screen.p[k]);
			if (ok && depthBuffer)
			{
				// Hidden when its corners and its centre are all behind the occluders.
				Point centre{0, 0};
				float centreDepth = 0;
				bool hidden = true;
				for (size_t k = 0; k < count && hidden; ++k)
				{
					hidden = depthBuffer->Hidden(screen.p[k], -clipped[k].z);
					centre.x += screen.p[k].x / count;
					centre.y += screen.p[k].y / count;
					centreDepth += -clipped[k].z / count;
				}
				if (hidden && depthBuffer->Hidden(centre, centreDepth))
					continue;
			}
			if (ok && !OutsideViewport(screen, viewport))
				out.push_back(screen);
		}
	};
	std::vector<std::vector<ScreenPrimitive>> results(work.size());
	const unsigned cores = std::max(1u, std::thread::hardware_concurrency());
	const size_t threads = total < 40000 || work.size() < 2 ? 1 : std::min<size_t>({work.size(), cores > 2 ? cores - 1 : 1, 8});
	if (threads <= 1)
	{
		for (size_t k = 0; k < work.size(); ++k)
			projectRange(work[k], results[k]);
	}
	else
	{
		std::atomic<size_t> next{0};
		auto worker = [&] {
			for (size_t k = next++; k < work.size(); k = next++)
				projectRange(work[k], results[k]);
		};
		std::vector<std::thread> pool;
		for (size_t t = 1; t < threads; ++t)
			pool.emplace_back(worker);
		worker();
		for (auto& thread : pool)
			thread.join();
	}
	static thread_local std::vector<const ScreenPrimitive*> s_pass;
	for (size_t pass = 0; pass < 4; ++pass)
	{
		s_pass.clear();
		for (size_t k = 0; k < work.size(); ++k)
			if (work[k].pass == pass)
				for (const auto& primitive : results[k])
					s_pass.push_back(&primitive);
		AppendNearest(s_pass, (pass & 1) ? budget.lines : budget.triangles, output);
	}
	return true;
}
}
