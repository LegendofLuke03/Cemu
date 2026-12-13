#pragma once

void LatteOverlay_init();
void LatteOverlay_render(bool pad_view);
// Uploads the images which Python script overlays are about to draw and lets go of the freed ones. Each renderer calls this
// in ImguiBegin for the main window, at a point where it can create textures (on Vulkan before the imgui render pass begins).
void LatteOverlay_prepareScriptImages();
// Releases the textures of all script images. Each renderer calls this in Shutdown, while it can still destroy textures.
void LatteOverlay_releaseScriptImages();
// Draws Python script overlays over the game image rectangle (physical window pixels).
void LatteOverlay_renderScripts(bool pad_view, sint32 imageX, sint32 imageY, sint32 imageWidth, sint32 imageHeight);
void LatteOverlay_updateStats(double fps, sint32 drawcalls, sint32 fastDrawcalls);

void LatteOverlay_pushNotification(const std::string& text, sint32 duration);