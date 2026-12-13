#pragma once

#include <wx/checkbox.h>
#include <wx/frame.h>
#include <wx/timer.h>
#include <wx/treelist.h>
#include <filesystem>
#include <map>
#include <set>
#include <string>
#include <vector>

class wxTextCtrl;
class wxStaticText;

// Scripts panel modelled on the Dolphin fork's: the script folder as a tree, a
// checkbox per script that starts/stops it, favourites, restart, and the output log.
class ScriptingWindow final : public wxFrame
{
public:
	explicit ScriptingWindow(wxWindow* parent);
	~ScriptingWindow() override;

	// The folder shown in the panel: the one chosen with "Choose folder...", else
	// Cemu's data-folder `scripts`, else the scripts bundled with this build.
	static std::filesystem::path ScriptDirectory();
	// Enables every `_*.py` script in the folder, like Dolphin's autorun scripts.
	static void AutoRunScripts();

private:
	struct Settings
	{
		std::filesystem::path folder;
		std::set<std::filesystem::path> favorites;
	};
	static Settings LoadSettings();
	static void SaveSettings(const Settings& settings);
	static std::vector<std::filesystem::path> ListScripts(const std::filesystem::path& root);

	void Rebuild();
	wxTreeListItem FolderItem(const std::filesystem::path& relative);
	void AddScript(wxTreeListItem parent, const std::filesystem::path& path, const wxString& label);
	void RefreshState();
	wxCheckBoxState RefreshFolder(wxTreeListItem folder);
	void CollectScripts(wxTreeListItem folder, std::vector<std::filesystem::path>& scripts) const;
	void RescanIfChanged();
	std::filesystem::path PathOf(wxTreeListItem item) const;
	std::filesystem::path Selected() const;
	void SetScriptEnabled(const std::filesystem::path& path, bool enabled);
	void ToggleFavorite(const std::filesystem::path& path);
	void ChooseFolder();
	void ShowMenu(wxTreeListItem item);

	wxTreeListCtrl* m_tree{};
	wxTextCtrl* m_log{};
	wxStaticText* m_folderLabel{};
	wxStaticText* m_status{};
	wxTimer m_timer;
	Settings m_settings;
	std::filesystem::path m_root;
	std::vector<std::filesystem::path> m_listing;
	std::map<void*, std::filesystem::path> m_paths;            // script items by item id
	std::multimap<std::filesystem::path, wxTreeListItem> m_items; // a favourite appears twice
	std::map<std::filesystem::path, wxTreeListItem> m_folders; // by path relative to the root
	std::vector<wxTreeListItem> m_topFolders;
	std::set<std::filesystem::path> m_expanded; // folders the user opened (they start collapsed), kept over rebuilds
	unsigned m_ticks = 0;
};
