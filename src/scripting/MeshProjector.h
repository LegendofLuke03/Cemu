#pragma once

#include "scripting/Scripting.h"

#include <cstdint>
#include <vector>

// Turns a script MeshScene into screen-space primitives for one frame: view
// transform, near-plane clipping, projection, distance/screen culling, a budget
// that keeps the nearest primitives, and far-to-near (painter's) ordering.
// Pure C++ so it runs on the render thread and in the host tests.
namespace MeshProjector
{
struct Point
{
	float x, y;
};

struct ScreenPrimitive
{
	Point p[4];
	uint8_t count; // 2 = line, 3 = triangle, 4 = clipped quad (drawn as two triangles)
	uint32_t color; // 0xAARRGGBB with opacity applied
	float depth;    // distance along the view direction; larger is farther
	bool onTop;
	float lineThickness; // the scene's line thickness (lines only)
};

struct Viewport
{
	float x, y, width, height;
};

struct Budget
{
	size_t triangles; // filled primitives kept (nearest first)
	size_t lines;
};

// Merges several scenes' Project output into one painter's order: non-on-top fills, non-on-top
// lines, on-top fills, on-top lines, each far to near.
void SortMerged(std::vector<ScreenPrimitive>& primitives);

// Appends this frame's primitives to output, ordered so they can be drawn front to
// back of the vector: non-on-top fills, non-on-top lines, then on-top fills/lines,
// each far to near. Returns false when the scene is disabled or has no camera.
bool Project(const Scripting::MeshScene& scene, const Viewport& viewport, const Budget& budget,
	std::vector<ScreenPrimitive>& output);
}
