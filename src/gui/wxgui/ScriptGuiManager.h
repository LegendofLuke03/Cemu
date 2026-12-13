#pragma once

#include <wx/event.h>
#include <wx/timer.h>
#include <cstdint>
#include <map>

class wxWindow;
class ScriptGuiFrame;

// Mirrors the windows that Python scripts create with cemu.gui as native frames.
// Polls ScriptGui on the UI thread; user input is written back into ScriptGui for
// scripts to read on their next frame. Lives for the whole Cemu session.
class ScriptGuiManager final : public wxEvtHandler
{
public:
	explicit ScriptGuiManager(wxWindow* parent);
	~ScriptGuiManager() override;

private:
	void Sync();

	wxWindow* m_parent;
	wxTimer m_timer;
	uint64_t m_version = 0;
	std::map<uint64_t, ScriptGuiFrame*> m_frames;
};
