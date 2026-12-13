#include "Cafe/HW/Latte/Core/LatteOverlay.h"
#include "Cafe/HW/Latte/Core/LattePerformanceMonitor.h"
#include "Cafe/HW/Latte/Renderer/Renderer.h"
#include "Cafe/Account/Account.h"
#include "config/CemuConfig.h"
#include "config/ActiveSettings.h"
#include "WindowSystem.h"

#include <imgui.h>
#include "resource/IconsFontAwesome5.h"
#include "imgui/imgui_extension.h"

#include "input/InputManager.h"
#include "util/SystemInfo/SystemInfo.h"
#include "scripting/Scripting.h"
#include "scripting/ScriptGui.h"
#include "scripting/MeshProjector.h"

#include <algorithm>
#include <chrono>
#include <cstring>
#include <cmath>
#include <cinttypes>
#include <unordered_map>

struct OverlayStats
{
	OverlayStats() {};

	int processor_count = 1;
	ProcessorTime processor_time_cemu;
	std::vector<ProcessorTime> processor_times;

	double fps{};
	uint32 draw_calls_per_frame{};
	uint32 fast_draw_calls_per_frame{};
	float cpu_usage{}; // cemu cpu usage in %
	std::vector<float> cpu_per_core; // global cpu usage in % per core
	uint32 ram_usage{}; // ram usage in MB

	int vramUsage{}, vramTotal{}; // vram usage in mb
} g_state{};

extern std::atomic_int g_compiled_shaders_total;
extern std::atomic_int g_compiled_shaders_async;
extern std::atomic_int g_shaderStateCacheSetCount;
extern std::atomic_int g_shaderStateCacheSetAuxCount;

std::atomic_int g_compiling_pipelines;
std::atomic_int g_compiling_pipelines_async;
std::atomic_uint64_t g_compiling_pipelines_syncTimeSum;

extern std::mutex g_friend_notification_mutex;
extern std::vector< std::pair<std::string, int> > g_friend_notifications;

std::mutex g_notification_mutex;
std::vector< std::pair<std::string, int> > g_notifications;

void LatteOverlay_pushNotification(const std::string& text, sint32 duration)
{
	std::unique_lock lock(g_notification_mutex);
	g_notifications.emplace_back(text, duration);
}

struct OverlayList
{
	std::wstring text;
	float pos_x = 0;
	float pos_y = 0;
	float width;

	OverlayList(std::wstring text, float width)
		: text(std::move(text)), width(width) {}
};

const auto kPopupFlags = ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_AlwaysAutoResize | ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoFocusOnAppearing | ImGuiWindowFlags_NoNav;

const float kBackgroundAlpha = 0.65f;
void LatteOverlay_renderOverlay(ImVec2& position, ImVec2& pivot, sint32 direction, float fontSize, bool pad)
{
	auto& config = GetConfig();

	const auto font = ImGui_GetFont(fontSize);
	ImGui::PushFont(font);

	const ImVec4 color = ImGui::ColorConvertU32ToFloat4(config.overlay.text_color);
	ImGui::PushStyleColor(ImGuiCol_Text, color);
	// stats overlay
	if (config.overlay.fps || config.overlay.drawcalls || config.overlay.cpu_usage || config.overlay.cpu_per_core_usage || config.overlay.ram_usage)
	{
		ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
		ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
		if (ImGui::Begin("Stats overlay", nullptr, kPopupFlags))
		{
			if (config.overlay.fps)
				ImGui::Text("FPS: %.2lf", g_state.fps);

			if (config.overlay.drawcalls)
				ImGui::Text("Draws/f: %d (fast: %d)", g_state.draw_calls_per_frame, g_state.fast_draw_calls_per_frame);

			if (config.overlay.cpu_usage)
				ImGui::Text("CPU: %.2lf%%", g_state.cpu_usage);

			if (config.overlay.cpu_per_core_usage)
			{
				for (sint32 i = 0; i < g_state.processor_count; ++i)
				{
					ImGui::Text("CPU #%d: %.2lf%%", i + 1, g_state.cpu_per_core[i]);
				}
			}

			if (config.overlay.ram_usage)
				ImGui::Text("RAM: %dMB", g_state.ram_usage);

			if(config.overlay.vram_usage && g_state.vramUsage != -1 && g_state.vramTotal != -1)
				ImGui::Text("VRAM: %dMB / %dMB", g_state.vramUsage, g_state.vramTotal);

			if (config.overlay.debug)
			{
				// general debug info
				ImGui::Text("--- Debug info ---");
				ImGui::Text("IndexUploadPerFrame: %dKB", (performanceMonitor.stats.indexDataUploadPerFrame+1023)/1024);
				ImGui::Text("SHCSets: %d / %d", g_shaderStateCacheSetCount.load(), g_shaderStateCacheSetAuxCount.load());
				// backend specific info
				g_renderer->AppendOverlayDebugInfo();
			}

			position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
		}
		ImGui::End();
	}

	ImGui::PopStyleColor();
	ImGui::PopFont();
}

void LatteOverlay_RenderNotifications(ImVec2& position, ImVec2& pivot, sint32 direction, float fontSize, bool pad)
{
	auto& config = GetConfig();

	const auto font = ImGui_GetFont(fontSize);
	ImGui::PushFont(font);

	const ImVec4 color = ImGui::ColorConvertU32ToFloat4(config.notification.text_color);
	ImGui::PushStyleColor(ImGuiCol_Text, color);

	// selected controller profiles in the beginning
	if (config.notification.controller_profiles)
	{
		static bool s_init_overlay = false;
		if (!s_init_overlay)
		{
			static std::chrono::steady_clock::time_point s_started = tick_cached();

			const auto now = tick_cached();
			if (std::chrono::duration_cast<std::chrono::milliseconds>(now - s_started).count() <= 5000)
			{
				// active account
				ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
				ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
				if (ImGui::Begin("Active account", nullptr, kPopupFlags))
				{
					ImGui::TextUnformatted((const char*)ICON_FA_USER);
					ImGui::SameLine();

					static std::string s_mii_name;
					if (s_mii_name.empty())
					{
						auto tmp_view = Account::GetAccount(ActiveSettings::GetPersistentId()).GetMiiName();
						std::wstring tmp{ tmp_view };
						s_mii_name = boost::nowide::narrow(tmp);
					}
					ImGui::TextUnformatted(s_mii_name.c_str());

					position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
				}
				ImGui::End();
				
				// controller
				std::vector<std::pair<int, std::string>> profiles;
				auto& input_manager = InputManager::instance();
				for (int i = 0; i < InputManager::kMaxController; ++i)
				{
					const auto controller = input_manager.get_controller(i);
					if (!controller)
						continue;

					const auto& profile_name = controller->get_profile_name();
					if (profile_name.empty())
						continue;

					profiles.emplace_back(i, profile_name);
				}

				if (!profiles.empty())
				{
					ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
					ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
					if (ImGui::Begin("Controller profile names", nullptr, kPopupFlags))
					{
						auto it = profiles.cbegin();
						ImGui::TextUnformatted((const char*)ICON_FA_GAMEPAD);
						ImGui::SameLine();
						ImGui::Text("Player %d: %s", it->first + 1, it->second.c_str());

						for (++it; it != profiles.cend(); ++it)
						{
							ImGui::Separator();
							ImGui::TextUnformatted((const char*)ICON_FA_GAMEPAD);
							ImGui::SameLine();
							ImGui::Text("Player %d: %s", it->first + 1, it->second.c_str());
						}

						position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
					}
					ImGui::End();
				}
				else
					s_init_overlay = true;
			}
			else
				s_init_overlay = true;
		}
	}

	if (config.notification.friends)
	{
		static std::vector< std::pair<std::string, std::chrono::steady_clock::time_point> > s_friend_list;

		std::unique_lock lock(g_friend_notification_mutex);
		if (!g_friend_notifications.empty())
		{
			const auto tick = tick_cached();

			for (const auto& entry : g_friend_notifications)
			{
				s_friend_list.emplace_back(entry.first, tick + std::chrono::milliseconds(entry.second));
			}

			g_friend_notifications.clear();
		}

		if (!s_friend_list.empty())
		{
			ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
			ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
			if (ImGui::Begin("Friends overlay", nullptr, kPopupFlags))
			{
				const auto tick = tick_cached();
				for (auto it = s_friend_list.cbegin(); it != s_friend_list.cend();)
				{
					ImGui::TextUnformatted(it->first.c_str(), it->first.c_str() + it->first.size());
					if (tick >= it->second)
						it = s_friend_list.erase(it);
					else
						++it;
				}

				position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
			}
			ImGui::End();
		}
	}

	// low battery warning
	if (config.notification.controller_battery)
	{
		std::vector<int> batteries;
		auto& input_manager = InputManager::instance();
		for (int i = 0; i < InputManager::kMaxController; ++i)
		{
			const auto controller = input_manager.get_controller(i);
			if (!controller)
				continue;

			if (controller->is_battery_low())
				batteries.emplace_back(i);
		}

		if (!batteries.empty())
		{
			static std::chrono::steady_clock::time_point s_last_tick = tick_cached();
			static bool s_blink_state = false;
			const auto now = tick_cached();

			if (std::chrono::duration_cast<std::chrono::milliseconds>(now - s_last_tick).count() >= 750)
			{
				s_blink_state = !s_blink_state;
				s_last_tick = now;
			}

			ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
			ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
			if (ImGui::Begin("Low battery overlay", nullptr, kPopupFlags))
			{
				auto it = batteries.cbegin();
				ImGui::TextUnformatted((const char*)(s_blink_state ? ICON_FA_BATTERY_EMPTY : ICON_FA_BATTERY_QUARTER));
				ImGui::SameLine();
				ImGui::Text("Player %d", *it + 1);

				for (++it; it != batteries.cend(); ++it)
				{
					ImGui::Separator();
					ImGui::TextUnformatted((const char*)(s_blink_state ? ICON_FA_BATTERY_EMPTY : ICON_FA_BATTERY_QUARTER));
					ImGui::SameLine();
					ImGui::Text("Player %d", *it + 1);
				}

				position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
			}
			ImGui::End();
		}
	}

	if (config.notification.shader_compiling)
	{
		static int32_t s_shader_count = 0;
		static int32_t s_shader_count_async = 0;
		if (s_shader_count > 0 || g_compiled_shaders_total > 0)
		{
			const int tmp = g_compiled_shaders_total.exchange(0);
			const int tmpAsync = g_compiled_shaders_async.exchange(0);
			s_shader_count += tmp;
			s_shader_count_async += tmpAsync;

			static std::chrono::steady_clock::time_point s_last_tick = tick_cached();
			const auto now = tick_cached();

			if (tmp > 0)
				s_last_tick = now;

			if (std::chrono::duration_cast<std::chrono::milliseconds>(now - s_last_tick).count() >= 2500)
			{
				s_shader_count = 0;
				s_shader_count_async = 0;
			}

			if (s_shader_count > 0)
			{
				ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
				ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
				if (ImGui::Begin("Compiling shaders overlay", nullptr, kPopupFlags))
				{
					ImRotateStart();
					ImGui::TextUnformatted((const char*)ICON_FA_SPINNER);

					const auto ticks = std::chrono::time_point_cast<std::chrono::milliseconds>(now);
					ImRotateEnd(0.001f * ticks.time_since_epoch().count());
					ImGui::SameLine();

					if (s_shader_count_async > 0 && GetConfig().async_compile) // the latter condition is to never show async count when async isn't enabled. Since it can be confusing to the user
					{
						if(s_shader_count > 1)
							ImGui::Text("Compiled %d new shaders... (%d async)", s_shader_count, s_shader_count_async);
						else
							ImGui::Text("Compiled %d new shader... (%d async)", s_shader_count, s_shader_count_async);
					}
					else
					{
						if (s_shader_count > 1)
							ImGui::Text("Compiled %d new shaders...", s_shader_count);
						else
							ImGui::Text("Compiled %d new shader...", s_shader_count);
					}

					position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
				}
				ImGui::End();
			}
		}
		
		static int32_t s_pipeline_count = 0;
		static int32_t s_pipeline_count_async = 0;
		if (s_pipeline_count > 0 || g_compiling_pipelines > 0)
		{
			const int tmp = g_compiling_pipelines.exchange(0);
			const int tmpAsync = g_compiling_pipelines_async.exchange(0);
			s_pipeline_count += tmp;
			s_pipeline_count_async += tmpAsync;

			static std::chrono::steady_clock::time_point s_last_tick = tick_cached();
			const auto now = tick_cached();

			if (tmp > 0)
				s_last_tick = now;

			if (std::chrono::duration_cast<std::chrono::milliseconds>(now - s_last_tick).count() >= 2500)
			{
				s_pipeline_count = 0;
				s_pipeline_count_async = 0;
			}

			if (s_pipeline_count > 0)
			{
				ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
				ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
				if (ImGui::Begin("Compiling pipeline overlay", nullptr, kPopupFlags))
				{
					ImRotateStart();
					ImGui::TextUnformatted((const char*)ICON_FA_SPINNER);

					const auto ticks = std::chrono::time_point_cast<std::chrono::milliseconds>(now);
					ImRotateEnd(0.001f * ticks.time_since_epoch().count());
					ImGui::SameLine();

#ifdef CEMU_DEBUG_ASSERT
					uint64 totalTime = g_compiling_pipelines_syncTimeSum / 1000000ull;
					if (s_pipeline_count_async > 0)
					{
						if (s_pipeline_count > 1)
							ImGui::Text("Compiled %d new pipelines... (%d async) TotalSync: %" PRIu64 "ms", s_pipeline_count, s_pipeline_count_async, totalTime);
						else
							ImGui::Text("Compiled %d new pipeline... (%d async) TotalSync: %" PRIu64 "ms", s_pipeline_count, s_pipeline_count_async, totalTime);
					}
					else
					{
						if (s_pipeline_count > 1)
							ImGui::Text("Compiled %d new pipelines... TotalSync: %" PRIu64 "ms", s_pipeline_count, totalTime);
						else
							ImGui::Text("Compiled %d new pipeline... TotalSync: %" PRIu64 "ms", s_pipeline_count, totalTime);
					}
#else
					if (s_pipeline_count_async > 0)
					{
						if (s_pipeline_count > 1)
							ImGui::Text("Compiled %d new pipelines... (%d async)", s_pipeline_count, s_pipeline_count_async);
						else
							ImGui::Text("Compiled %d new pipeline... (%d async)", s_pipeline_count, s_pipeline_count_async);
					}
					else
					{
						if (s_pipeline_count > 1)
							ImGui::Text("Compiled %d new pipelines...", s_pipeline_count);
						else
							ImGui::Text("Compiled %d new pipeline...", s_pipeline_count);
					}
#endif
					position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
				}
				ImGui::End();
			}
		}
	}

	// misc notifications
	static std::vector< std::pair<std::string, std::chrono::steady_clock::time_point> > s_misc_notifications;

	std::unique_lock misc_lock(g_notification_mutex);
	if (!g_notifications.empty())
	{
		const auto tick = tick_cached();

		for (const auto& entry : g_notifications)
		{
			s_misc_notifications.emplace_back(entry.first, tick + std::chrono::milliseconds(entry.second));
		}

		g_notifications.clear();
	}
	misc_lock.unlock();

	if (!s_misc_notifications.empty())
	{
		ImGui::SetNextWindowPos(position, ImGuiCond_Always, pivot);
		ImGui::SetNextWindowBgAlpha(kBackgroundAlpha);
		if (ImGui::Begin("Misc notifications", nullptr, kPopupFlags))
		{
			const auto tick = tick_cached();
			for (auto it = s_misc_notifications.cbegin(); it != s_misc_notifications.cend();)
			{
				ImGui::TextUnformatted(it->first.c_str(), it->first.c_str() + it->first.size());
				if (tick >= it->second)
					it = s_misc_notifications.erase(it);
				else
					++it;
			}

			position.y += (ImGui::GetWindowSize().y + 10.0f) * direction;
		}
		ImGui::End();
	}
	ImGui::PopStyleColor();
	ImGui::PopFont();
}

void LatteOverlay_translateScreenPosition(ScreenPosition pos, const Vector2f& window_size, ImVec2& position, ImVec2& pivot, sint32& direction)
{
	switch (pos)
	{
	case ScreenPosition::kTopLeft:
		position = { 10, 10 };
		pivot = { 0, 0 };
		direction = 1;
		break;
	case ScreenPosition::kTopCenter:
		position = { window_size.x / 2.0f, 10 };
		pivot = { 0.5f, 0 };
		direction = 1;
		break;
	case ScreenPosition::kTopRight:
		position = { window_size.x - 10, 10 };
		pivot = { 1, 0 };
		direction = 1;
		break;
	case ScreenPosition::kBottomLeft:
		position = { 10, window_size.y - 10 };
		pivot = { 0, 1 };
		direction = -1;
		break;
	case ScreenPosition::kBottomCenter:
		position = { window_size.x / 2.0f, window_size.y - 10 };
		pivot = { 0.5f, 1 };
		direction = -1;
		break;
	case ScreenPosition::kBottomRight:
		position = { window_size.x - 10, window_size.y - 10 };
		pivot = { 1, 1 };
		direction = -1;
		break;
	default:
		UNREACHABLE;
	}
}

void LatteOverlay_render(bool pad_view)
{
	const auto& config = GetConfig();
	if(config.overlay.position == ScreenPosition::kDisabled && config.notification.position == ScreenPosition::kDisabled)
		return;

	sint32 w = 0, h = 0;
	if (pad_view && WindowSystem::IsPadWindowOpen())
		WindowSystem::GetPadWindowPhysSize(w, h);
	else
		WindowSystem::GetWindowPhysSize(w, h);

	if (w == 0 || h == 0)
		return;

	const Vector2f window_size{ (float)w,(float)h };

	float fontDPIScale = !pad_view ? WindowSystem::GetWindowDPIScale() : WindowSystem::GetPadDPIScale();

	float overlayFontSize = 14.0f * (float)config.overlay.text_scale / 100.0f * fontDPIScale;

	// test if fonts are already precached
	if (!ImGui_GetFont(overlayFontSize))
		return;

	float notificationsFontSize = 14.0f * (float)config.notification.text_scale / 100.0f * fontDPIScale;
	
	if (!ImGui_GetFont(notificationsFontSize))
		return;

	ImVec2 position{}, pivot{};
	sint32 direction{};

	if (config.overlay.position != ScreenPosition::kDisabled)
	{
		LatteOverlay_translateScreenPosition(config.overlay.position, window_size, position, pivot, direction);
		LatteOverlay_renderOverlay(position, pivot, direction, overlayFontSize, pad_view);
	}
	

	if (config.notification.position != ScreenPosition::kDisabled)
	{
		if(config.overlay.position != config.notification.position)
			LatteOverlay_translateScreenPosition(config.notification.position, window_size, position, pivot, direction);

		LatteOverlay_RenderNotifications(position, pivot, direction, notificationsFontSize, pad_view);
	}
}

// Script text scales with the game image, so its pixel size changes every frame while the window
// is resized. Each new size would add a font to ImGui's shared atlas for good (until it outgrows the
// GPU texture limit), so script text only ever loads fonts from this fixed ladder and ImGui scales
// the nearest one to the exact size.
static ImFont* LatteOverlay_scriptFont(float size, ImFont* fallback)
{
	static constexpr int kSizes[] = {8, 10, 12, 14, 16, 18, 20, 24, 28, 32, 40, 48, 64};
	int best = kSizes[0];
	for (const int candidate : kSizes)
		if (std::abs((float)candidate - size) < std::abs((float)best - size))
			best = candidate;
	ImFont* font = ImGui_GetFont((float)best);
	return font ? font : fallback;
}

// Textures of the script images (overlay.load_image), owned by the current renderer. Only used by the render thread.
struct ScriptImageTexture
{
	std::weak_ptr<const Scripting::OverlayImage> image; // expires once the image is freed and no drawing names it
	ImTextureID id{}; // null if the renderer could not create the texture, it is not attempted again
};
static std::unordered_map<uint64, ScriptImageTexture> s_scriptImageTextures; // by image id, which is never reused
// The drawing of the frame that is being prepared, so that its images are the ones which were uploaded for it
static std::shared_ptr<const std::vector<Scripting::OverlayCommand>> s_scriptCommands;

void LatteOverlay_prepareScriptImages()
{
	// Spread the work over several frames when a script loads or frees many images. An image which is not uploaded yet is
	// left out of the drawing until it is; one upload is always allowed so that large images get their turn.
	constexpr size_t kMaxUploadsPerFrame = 32;
	constexpr size_t kMaxUploadBytesPerFrame = 4 * 1024 * 1024;
	constexpr size_t kMaxReleasesPerFrame = 64;

	s_scriptCommands = Scripting::GetOverlay();

	size_t releases = 0;
	for (auto it = s_scriptImageTextures.begin(); it != s_scriptImageTextures.end() && releases < kMaxReleasesPerFrame;)
	{
		if (!it->second.image.expired())
		{
			++it;
			continue;
		}
		if (it->second.id)
			g_renderer->ReleaseRGBATexture(it->second.id);
		it = s_scriptImageTextures.erase(it);
		releases++;
	}

	// The first image that did not fit last frame's allowance is uploaded first, so that a large image (or one
	// drawn late) is not starved by new images that keep appearing before it in draw order.
	static uint64 s_waitingImageId = 0;
	size_t uploads = 0, uploadedBytes = 0;
	uint64 firstSkipped = 0;
	auto upload = [&](const std::shared_ptr<const Scripting::OverlayImage>& shared) {
		const Scripting::OverlayImage& image = *shared;
		const ImTextureID id = g_renderer->CreateRGBATexture(image.pixels.data(), {(sint32)image.width, (sint32)image.height});
		if (!id)
			cemuLog_log(LogType::Force, "Failed to create a {}x{} texture for a script overlay image", image.width, image.height);
		s_scriptImageTextures.emplace(image.id, ScriptImageTexture{shared, id});
		uploads++;
		uploadedBytes += image.pixels.size();
	};
	if (s_waitingImageId && s_scriptImageTextures.find(s_waitingImageId) == s_scriptImageTextures.end())
	{
		for (const auto& command : *s_scriptCommands)
		{
			if (command.kind == Scripting::OverlayCommand::Kind::Image && command.image &&
				command.image->id == s_waitingImageId)
			{
				upload(command.image);
				break;
			}
		}
	}
	for (const auto& command : *s_scriptCommands)
	{
		if (command.kind != Scripting::OverlayCommand::Kind::Image || !command.image)
			continue;
		const Scripting::OverlayImage& image = *command.image;
		if (s_scriptImageTextures.find(image.id) != s_scriptImageTextures.end())
			continue;
		if (uploads >= kMaxUploadsPerFrame || (uploads > 0 && uploadedBytes + image.pixels.size() > kMaxUploadBytesPerFrame))
		{
			if (!firstSkipped)
				firstSkipped = image.id;
			continue;
		}
		upload(command.image);
	}
	s_waitingImageId = firstSkipped;
}

void LatteOverlay_releaseScriptImages()
{
	for (const auto& [imageId, texture] : s_scriptImageTextures)
	{
		if (texture.id)
			g_renderer->ReleaseRGBATexture(texture.id);
	}
	s_scriptImageTextures.clear();
	s_scriptCommands.reset();
}

void LatteOverlay_renderScripts(bool pad_view, sint32 imageX, sint32 imageY, sint32 imageWidth, sint32 imageHeight)
{
	if (pad_view || imageWidth <= 0 || imageHeight <= 0)
		return;
	{
		// Publish the pointer in script canvas coordinates (for click-to-select and free cam).
		auto& input = InputManager::instance();
		Scripting::PointerState pointer;
		const auto position = input.get_mouse_position(false);
		pointer.x = (float)(position.x - imageX) * Scripting::kOverlayWidth / (float)imageWidth;
		pointer.y = (float)(position.y - imageY) * Scripting::kOverlayHeight / (float)imageHeight;
		pointer.inside = pointer.x >= 0 && pointer.y >= 0 && pointer.x < Scripting::kOverlayWidth &&
			pointer.y < Scripting::kOverlayHeight;
		{
			std::shared_lock lock(input.m_main_mouse.m_mutex);
			pointer.left = input.m_main_mouse.left_down;
			pointer.right = input.m_main_mouse.right_down;
		}
		Scripting::SetPointer(pointer);
	}
	auto commands = std::exchange(s_scriptCommands, nullptr);
	if (!commands)
		commands = Scripting::GetOverlay();
	const auto messages = ScriptGui::ActiveOsdMessages();
	const auto scenes = Scripting::GetMeshScenes();
	size_t enabledScenes = 0;
	for (const auto& scene : *scenes)
		enabledScenes += scene->state.enabled ? 1 : 0;
	if (commands->empty() && messages.empty() && enabledScenes == 0)
		return;
	// Script coordinates use a fixed canvas stretched over the image Cemu actually drew,
	// so they follow the game's picture regardless of window size or aspect setting.
	const float scaleX = (float)imageWidth / Scripting::kOverlayWidth;
	const float scaleY = (float)imageHeight / Scripting::kOverlayHeight;
	const float scale = std::min(scaleX, scaleY);
	auto point = [&](float x, float y) { return ImVec2((float)imageX + x * scaleX, (float)imageY + y * scaleY); };
	// Without RendererHasVtxOffset (Cemu's Vulkan backend) one draw list must stay
	// below 64K vertices or 16-bit indices wrap; stop early rather than corrupt it.
	const bool largeMeshes = (ImGui::GetIO().BackendFlags & ImGuiBackendFlags_RendererHasVtxOffset) != 0;
	constexpr int kSmallMeshVertexBudget = 60000;
	ImDrawList* drawList = ImGui::GetBackgroundDrawList();
	ImFont* defaultFont = ImGui::GetFont();
	// Keep script drawing on the game picture: world lines that run off-screen would otherwise
	// cross the letterbox bars when the window's aspect differs from the game's.
	drawList->PushClipRect(ImVec2((float)imageX, (float)imageY),
		ImVec2((float)(imageX + imageWidth), (float)(imageY + imageHeight)), true);
	// World meshes (collision, colliders etc.), one scene per script: projected natively, nearest
	// primitives within budget (the vertex room is shared between the scenes).
	if (enabledScenes)
	{
		static thread_local std::vector<MeshProjector::ScreenPrimitive> s_primitives;
		// The same meshes seen through the same camera as last frame (standing still): the projection is reused.
		static std::vector<std::shared_ptr<const Scripting::MeshScene>> s_lastScenes;
		static int s_lastViewport[4]{};
		const int viewportKey[4] = {imageX, imageY, imageWidth, imageHeight};
		bool same = s_lastScenes.size() == scenes->size() && std::equal(std::begin(viewportKey), std::end(viewportKey),
			std::begin(s_lastViewport));
		for (size_t i = 0; same && i < scenes->size(); ++i)
		{
			const auto& a = *(*scenes)[i];
			const auto& b = *s_lastScenes[i];
			same = a.groups == b.groups && a.occluder == b.occluder && a.owner == b.owner
				&& std::memcmp(&a.state, &b.state, sizeof(a.state)) == 0;
		}
		const auto projectStart = std::chrono::steady_clock::now();
		if (!same)
		{
			s_primitives.clear();
			const size_t vertexRoom = (largeMeshes ? 1500000 : 50000) / enabledScenes; // leave room for labels
			for (const auto& mesh : *scenes)
			{
				if (!mesh->state.enabled)
					continue;
				const size_t triangleBudget = std::min<size_t>(mesh->state.maxTriangles, vertexRoom * 2 / 3 / 4);
				const size_t lineBudget = std::min<size_t>((size_t)mesh->state.maxTriangles * 3, vertexRoom / 3 / 8);
				MeshProjector::Project(*mesh, {(float)imageX, (float)imageY, (float)imageWidth, (float)imageHeight},
					{triangleBudget, lineBudget}, s_primitives);
			}
			if (enabledScenes > 1)
				MeshProjector::SortMerged(s_primitives);
			s_lastScenes.assign(scenes->begin(), scenes->end());
			std::copy(std::begin(viewportKey), std::end(viewportKey), std::begin(s_lastViewport));
		}
		const auto drawStart = std::chrono::steady_clock::now();
		for (const auto& mesh : *scenes)     // a free camera hides the (unrelated) game picture
		{
			const uint32 bg = mesh->state.background;
			if (mesh->state.enabled && (bg >> 24))
				drawList->AddRectFilled(ImVec2((float)imageX, (float)imageY),
					ImVec2((float)(imageX + imageWidth), (float)(imageY + imageHeight)),
					IM_COL32((bg >> 16) & 0xFF, (bg >> 8) & 0xFF, bg & 0xFF, bg >> 24));
		}
		const ImVec2 uv = ImGui::GetFontTexUvWhitePixel();
		const ImDrawListFlags savedFlags = drawList->Flags;
		drawList->Flags &= ~ImDrawListFlags_AntiAliasedFill; // dense meshes: no fringe vertices
		// Written in batches (one PrimReserve for thousands of primitives, under the 16-bit index limit): lines as
		// plain quads, fills as triangles / quads. Per-primitive AddLine calls cost the render thread a lot here.
		constexpr size_t kBatchVertices = 16000;
		size_t at = 0;
		while (at < s_primitives.size())
		{
			size_t end = at, vertices = 0, indices = 0;
			while (end < s_primitives.size() && vertices + 4 <= kBatchVertices)
			{
				const auto& primitive = s_primitives[end++];
				vertices += primitive.count == 2 ? 4 : primitive.count;
				indices += primitive.count == 3 ? 3 : 6;
			}
			drawList->PrimReserve(static_cast<int>(indices), static_cast<int>(vertices));
			for (; at < end; ++at)
			{
				const auto& primitive = s_primitives[at];
				const uint32 argb = primitive.color;
				const ImU32 color = IM_COL32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF);
				const auto& p = primitive.p;
				const ImDrawIdx base = static_cast<ImDrawIdx>(drawList->_VtxCurrentIdx);
				if (primitive.count == 2)
				{
					float dx = p[1].x - p[0].x, dy = p[1].y - p[0].y;
					const float length = std::sqrt(dx * dx + dy * dy);
					const float half = 0.5f * std::max(1.0f, primitive.lineThickness * scale);
					if (length > 1e-6f)
						dx = dx / length * half, dy = dy / length * half;
					else
						dx = half, dy = 0.0f;
					drawList->PrimWriteVtx(ImVec2(p[0].x - dy, p[0].y + dx), uv, color);
					drawList->PrimWriteVtx(ImVec2(p[1].x - dy, p[1].y + dx), uv, color);
					drawList->PrimWriteVtx(ImVec2(p[1].x + dy, p[1].y - dx), uv, color);
					drawList->PrimWriteVtx(ImVec2(p[0].x + dy, p[0].y - dx), uv, color);
				}
				else
					for (int i = 0; i < primitive.count; ++i)
						drawList->PrimWriteVtx(ImVec2(p[i].x, p[i].y), uv, color);
				drawList->PrimWriteIdx(base);
				drawList->PrimWriteIdx(static_cast<ImDrawIdx>(base + 1));
				drawList->PrimWriteIdx(static_cast<ImDrawIdx>(base + 2));
				if (primitive.count != 3)
				{
					drawList->PrimWriteIdx(base);
					drawList->PrimWriteIdx(static_cast<ImDrawIdx>(base + 2));
					drawList->PrimWriteIdx(static_cast<ImDrawIdx>(base + 3));
				}
			}
		}
		drawList->Flags = savedFlags;
		const auto drawEnd = std::chrono::steady_clock::now();
		Scripting::SetMeshTiming(std::chrono::duration<float, std::milli>(drawStart - projectStart).count(),
			std::chrono::duration<float, std::milli>(drawEnd - drawStart).count(),
			static_cast<uint32_t>(s_primitives.size()), same);
	}
	for (const auto& command : *commands)
	{
		if (!largeMeshes && drawList->VtxBuffer.Size > kSmallMeshVertexBudget)
			break;
		const uint32 argb = command.color;
		const ImU32 color = IM_COL32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF);
		const float thickness = std::max(1.0f, command.thickness * scale);
		const float* v = command.v;
		switch (command.kind)
		{
		case Scripting::OverlayCommand::Kind::Line:
			drawList->AddLine(point(v[0], v[1]), point(v[2], v[3]), color, thickness);
			break;
		case Scripting::OverlayCommand::Kind::Rect:
			drawList->AddRect(point(v[0], v[1]), point(v[2], v[3]), color, v[4] * scale, 0, thickness);
			break;
		case Scripting::OverlayCommand::Kind::RectFilled:
			drawList->AddRectFilled(point(v[0], v[1]), point(v[2], v[3]), color, v[4] * scale);
			break;
		case Scripting::OverlayCommand::Kind::Circle:
			drawList->AddCircle(point(v[0], v[1]), std::max(0.0f, v[2]) * scale, color, 0, thickness);
			break;
		case Scripting::OverlayCommand::Kind::CircleFilled:
			drawList->AddCircleFilled(point(v[0], v[1]), std::max(0.0f, v[2]) * scale, color);
			break;
		case Scripting::OverlayCommand::Kind::Triangle:
			drawList->AddTriangle(point(v[0], v[1]), point(v[2], v[3]), point(v[4], v[5]), color, thickness);
			break;
		case Scripting::OverlayCommand::Kind::TriangleFilled:
			drawList->AddTriangleFilled(point(v[0], v[1]), point(v[2], v[3]), point(v[4], v[5]), color);
			break;
		case Scripting::OverlayCommand::Kind::Text:
		{
			if (command.text.empty())
				break;
			const float size = v[2] * scale;
			ImFont* font = LatteOverlay_scriptFont(size, defaultFont);
			const char* begin = command.text.data();
			const char* end = begin + command.text.size();
			const ImVec2 at = point(v[0], v[1]);
			if (v[3] != 0.0f) // bold: dark outline, then the text struck twice one pixel apart
			{
				const float o = std::max(1.0f, std::round(size / 14.0f));
				const ImU32 outline = IM_COL32(0, 0, 0, std::min(230u, (argb >> 24) & 0xFF));
				for (const ImVec2 d : {ImVec2(-o, 0), ImVec2(o + 1, 0), ImVec2(0, -o), ImVec2(0, o), ImVec2(-o, -o),
										ImVec2(o + 1, o), ImVec2(-o, o), ImVec2(o + 1, -o)})
					drawList->AddText(font, size, ImVec2(at.x + d.x, at.y + d.y), outline, begin, end);
				drawList->AddText(font, size, ImVec2(at.x + 1, at.y), color, begin, end);
			}
			drawList->AddText(font, size, at, color, begin, end);
			break;
		}
		case Scripting::OverlayCommand::Kind::Image:
		{
			const auto it = command.image ? s_scriptImageTextures.find(command.image->id) : s_scriptImageTextures.end();
			if (it == s_scriptImageTextures.end() || !it->second.id)
				break; // not uploaded yet
			drawList->AddImage(it->second.id, point(v[0], v[1]), point(v[2], v[3]), ImVec2(v[4], v[5]), ImVec2(v[6], v[7]), color);
			break;
		}
		}
	}
	// gui.add_osd_message(): newest at the bottom-left, above the game image's edge.
	const float osdSize = 16.0f * scale;
	ImFont* osdFont = LatteOverlay_scriptFont(osdSize, nullptr);
	float y = (float)(imageY + imageHeight) - 12.0f * scale;
	for (auto it = messages.rbegin(); it != messages.rend(); ++it)
	{
		y -= osdSize * 1.35f;
		const uint32 argb = it->color;
		const ImVec2 position((float)imageX + 12.0f * scale, y);
		const char* begin = it->text.data();
		const char* end = begin + it->text.size();
		const ImVec2 extent = (osdFont ? osdFont : defaultFont)->CalcTextSizeA(osdSize, FLT_MAX, 0.0f, begin, end);
		drawList->AddRectFilled(ImVec2(position.x - 6, position.y - 3), ImVec2(position.x + extent.x + 6, position.y + extent.y + 3),
			IM_COL32(0, 0, 0, 150), 4.0f);
		drawList->AddText(osdFont ? osdFont : defaultFont, osdSize, position,
			IM_COL32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF), begin, end);
	}
	drawList->PopClipRect();
}

void LatteOverlay_init()
{
	g_state.processor_count = GetProcessorCount();

	g_state.processor_times.resize(g_state.processor_count);
	g_state.cpu_per_core.resize(g_state.processor_count);
}

static void UpdateStats_CemuCpu()
{
	ProcessorTime now;
	QueryProcTime(now);
	
	double cpu = ProcessorTime::Compare(g_state.processor_time_cemu, now);
	cpu /= g_state.processor_count;
	
	g_state.cpu_usage = cpu * 100;
	g_state.processor_time_cemu = now;
}

static void UpdateStats_CpuPerCore()
{
	std::vector<ProcessorTime> now(g_state.processor_count);
	QueryCoreTimes(g_state.processor_count, now);

	for (int32_t i = 0; i < g_state.processor_count; ++i)
	{
		double cpu = ProcessorTime::Compare(g_state.processor_times[i], now[i]);

		g_state.cpu_per_core[i] = cpu * 100;
		g_state.processor_times[i] = now[i];
	}
}

void LatteOverlay_updateStats(double fps, sint32 drawcalls, sint32 fastDrawcalls)
{
	if (GetConfig().overlay.position == ScreenPosition::kDisabled)
		return;

	g_state.fps = fps;
	g_state.draw_calls_per_frame = drawcalls;
	g_state.fast_draw_calls_per_frame = fastDrawcalls;
	UpdateStats_CemuCpu();
	UpdateStats_CpuPerCore();

	// update ram
	g_state.ram_usage = (QueryRamUsage() / 1000) / 1000;

	// update vram
	g_renderer->GetVRAMInfo(g_state.vramUsage, g_state.vramTotal);
}
