#include "ScriptingWindow.h"

#include "config/ActiveSettings.h"
#include "scripting/GuestMemory.h"
#include "scripting/ScriptGui.h"
#include "scripting/Scripting.h"
#include "wxHelper.h"

#include <wx/button.h>
#include <wx/clipbrd.h>
#include <wx/dirdlg.h>
#include <wx/menu.h>
#include <wx/msgdlg.h>
#include <wx/panel.h>
#include <wx/sizer.h>
#include <wx/splitter.h>
#include <wx/stattext.h>
#include <wx/textctrl.h>
#include <wx/utils.h>

#include <algorithm>
#include <fstream>

namespace fs = std::filesystem;

namespace
{
enum Column
{
	kColumnScript,
	kColumnFavorite,
	kColumnState,
};

fs::path Normalize(const fs::path& path)
{
	std::error_code error;
	auto canonical = fs::weakly_canonical(path, error);
	return (error ? path : canonical).lexically_normal();
}

fs::path SettingsFile()
{
	return ActiveSettings::GetConfigPath("scripting_panel.txt");
}

bool IsPackage(const fs::path& folder)
{
	std::error_code error;
	return fs::exists(folder / "__init__.py", error);
}

std::string FirstLine(const std::string& text)
{
	// Tracebacks end with the exception line, which is the useful part.
	std::string trimmed = text;
	while (!trimmed.empty() && (trimmed.back() == '\n' || trimmed.back() == '\r'))
		trimmed.pop_back();
	const auto start = trimmed.find_last_of('\n');
	return start == std::string::npos ? trimmed : trimmed.substr(start + 1);
}
}

ScriptingWindow::Settings ScriptingWindow::LoadSettings()
{
	Settings settings;
	std::ifstream file(SettingsFile());
	std::string line;
	while (std::getline(file, line))
	{
		const auto split = line.find('=');
		if (split == std::string::npos)
			continue;
		const std::string key = line.substr(0, split);
		const fs::path value = _utf8ToPath(line.substr(split + 1));
		if (key == "folder")
			settings.folder = value;
		else if (key == "favorite")
			settings.favorites.insert(Normalize(value));
	}
	return settings;
}

void ScriptingWindow::SaveSettings(const Settings& settings)
{
	std::ofstream file(SettingsFile(), std::ios::trunc);
	if (!settings.folder.empty())
		file << "folder=" << _pathToUtf8(settings.folder) << "\n";
	for (const auto& favorite : settings.favorites)
		file << "favorite=" << _pathToUtf8(favorite) << "\n";
}

fs::path ScriptingWindow::ScriptDirectory()
{
	std::error_code error;
	const auto settings = LoadSettings();
	if (!settings.folder.empty() && fs::is_directory(settings.folder, error))
		return settings.folder;
	const auto data = ActiveSettings::GetDataPath("scripts");
	if (fs::is_directory(data, error))
		return data;
	const auto executableDirectory = ActiveSettings::GetExecutablePath().parent_path();
	const auto bundled = executableDirectory.parent_path() / "SharedSupport" / "scripts";
	if (fs::is_directory(bundled, error))
		return bundled;
	return executableDirectory / "scripts";
}

// Runnable scripts under root: *.py files, skipping caches, hidden folders, host-side
// `tests` folders, and Python packages (library code such as `ww/`).
std::vector<fs::path> ScriptingWindow::ListScripts(const fs::path& root)
{
	std::vector<fs::path> result;
	std::error_code error;
	if (!fs::is_directory(root, error))
		return result;
	fs::recursive_directory_iterator it(root, fs::directory_options::skip_permission_denied, error), end;
	for (; !error && it != end; it.increment(error))
	{
		const auto& path = it->path();
		const std::string name = _pathToUtf8(path.filename());
		if (it->is_directory(error))
		{
			if (name.empty() || name[0] == '.' || name == "__pycache__" || name == "tests" || IsPackage(path) ||
				it.depth() >= 6)
				it.disable_recursion_pending();
			continue;
		}
		if (path.extension() == ".py" && name != "__init__.py")
			result.push_back(Normalize(path));
	}
	std::sort(result.begin(), result.end());
	return result;
}

void ScriptingWindow::AutoRunScripts()
{
	for (const auto& path : ListScripts(ScriptDirectory()))
		if (_pathToUtf8(path.filename()).rfind('_', 0) == 0)
			Scripting::SetEnabled(path, true);
}

ScriptingWindow::ScriptingWindow(wxWindow* parent)
	: wxFrame(parent, wxID_ANY, _("Python scripting"), wxDefaultPosition, wxSize(820, 720)), m_timer(this)
{
	m_settings = LoadSettings();
	auto* panel = new wxPanel(this);
	auto* layout = new wxBoxSizer(wxVERTICAL);

	auto* folderRow = new wxBoxSizer(wxHORIZONTAL);
	m_folderLabel = new wxStaticText(panel, wxID_ANY, wxEmptyString, wxDefaultPosition, wxDefaultSize,
		wxST_ELLIPSIZE_MIDDLE);
	auto* choose = new wxButton(panel, wxID_ANY, _("Choose folder…"));
	auto* reveal = new wxButton(panel, wxID_ANY, _("Open folder"));
	auto* refresh = new wxButton(panel, wxID_ANY, _("Refresh"));
	folderRow->Add(m_folderLabel, 1, wxALIGN_CENTER_VERTICAL | wxRIGHT, 8);
	folderRow->Add(choose, 0, wxRIGHT, 4);
	folderRow->Add(reveal, 0, wxRIGHT, 4);
	folderRow->Add(refresh, 0);
	layout->Add(folderRow, 0, wxEXPAND | wxALL, 10);

	auto* actions = new wxBoxSizer(wxHORIZONTAL);
	auto* restart = new wxButton(panel, wxID_ANY, _("Restart selected"));
	auto* favorite = new wxButton(panel, wxID_ANY, _("★ Favorite"));
	auto* stopAll = new wxButton(panel, wxID_ANY, _("Stop all"));
	auto* windows = new wxButton(panel, wxID_ANY, _("Show script windows"));
	actions->Add(restart, 0, wxRIGHT, 4);
	actions->Add(favorite, 0, wxRIGHT, 4);
	actions->Add(stopAll, 0, wxRIGHT, 4);
	actions->AddStretchSpacer();
	actions->Add(windows, 0);
	layout->Add(actions, 0, wxEXPAND | wxLEFT | wxRIGHT, 10);

	m_status = new wxStaticText(panel, wxID_ANY, wxEmptyString);
	layout->Add(m_status, 0, wxALL, 10);

	auto* splitter = new wxSplitterWindow(panel, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxSP_LIVE_UPDATE | wxSP_3DSASH);
	m_tree = new wxTreeListCtrl(splitter, wxID_ANY, wxDefaultPosition, wxDefaultSize,
		wxTL_SINGLE | wxTL_CHECKBOX | wxTL_3STATE);
	m_tree->AppendColumn(_("Script"), 430, wxALIGN_LEFT, wxCOL_RESIZABLE);
	m_tree->AppendColumn(L"★", 34, wxALIGN_CENTER, 0);
	m_tree->AppendColumn(_("State"), 280, wxALIGN_LEFT, wxCOL_RESIZABLE);

	auto* logPanel = new wxPanel(splitter);
	auto* logLayout = new wxBoxSizer(wxVERTICAL);
	auto* logHeader = new wxBoxSizer(wxHORIZONTAL);
	auto* clear = new wxButton(logPanel, wxID_ANY, _("Clear output"));
	logHeader->Add(new wxStaticText(logPanel, wxID_ANY, _("Output")), 1, wxALIGN_CENTER_VERTICAL);
	logHeader->Add(clear, 0);
	m_log = new wxTextCtrl(logPanel, wxID_ANY, wxEmptyString, wxDefaultPosition, wxDefaultSize,
		wxTE_MULTILINE | wxTE_READONLY | wxTE_DONTWRAP);
	m_log->SetFont(wxFontInfo(11).Family(wxFONTFAMILY_TELETYPE));
	logLayout->Add(logHeader, 0, wxEXPAND | wxTOP | wxBOTTOM, 4);
	logLayout->Add(m_log, 1, wxEXPAND);
	logPanel->SetSizer(logLayout);
	splitter->SplitHorizontally(m_tree, logPanel, 400);
	splitter->SetMinimumPaneSize(80);
	layout->Add(splitter, 1, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 10);
	panel->SetSizer(layout);

	choose->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { ChooseFolder(); });
	reveal->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { wxLaunchDefaultApplication(wxHelper::FromPath(m_root)); });
	refresh->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { Rebuild(); });
	restart->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) {
		if (const auto path = Selected(); !path.empty())
			Scripting::Restart(path);
	});
	favorite->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) {
		if (const auto path = Selected(); !path.empty())
			ToggleFavorite(path);
	});
	stopAll->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) {
		for (const auto& [path, id] : Scripting::GetEnabled())
			Scripting::SetEnabled(path, false);
		Scripting::StopAll();
		RefreshState();
	});
	windows->Bind(wxEVT_BUTTON, [](wxCommandEvent&) { ScriptGui::UiShowAllWindows(); });
	clear->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { m_log->Clear(); });

	m_tree->Bind(wxEVT_TREELIST_ITEM_CHECKED, [this](wxTreeListEvent& event) {
		const auto item = event.GetItem();
		const bool checked = m_tree->GetCheckedState(item) == wxCHK_CHECKED;
		if (const auto path = PathOf(item); !path.empty())
			SetScriptEnabled(path, checked);
		else
		{
			// A folder toggles every script inside it.
			std::vector<fs::path> scripts;
			CollectScripts(item, scripts);
			for (const auto& script : scripts)
				Scripting::SetEnabled(script, checked);
		}
		RefreshState();
	});
	m_tree->Bind(wxEVT_TREELIST_ITEM_ACTIVATED, [this](wxTreeListEvent& event) {
		const auto item = event.GetItem();
		if (const auto path = PathOf(item); !path.empty())
			SetScriptEnabled(path, !Scripting::IsEnabled(path));
		else if (m_tree->IsExpanded(item))
			m_tree->Collapse(item);
		else
			m_tree->Expand(item);
	});
	m_tree->Bind(wxEVT_TREELIST_ITEM_CONTEXT_MENU, [this](wxTreeListEvent& event) { ShowMenu(event.GetItem()); });
	Bind(wxEVT_TIMER, [this](wxTimerEvent&) { RefreshState(); });

	Rebuild();
	m_timer.Start(250);
}

ScriptingWindow::~ScriptingWindow()
{
	m_timer.Stop();
}

void ScriptingWindow::Rebuild()
{
	m_root = ScriptDirectory();
	m_listing = ListScripts(m_root);
	m_folderLabel->SetLabel(wxHelper::FromPath(m_root));
	m_folderLabel->SetToolTip(wxHelper::FromPath(m_root));
	for (const auto& [relative, item] : m_folders) // remember which folders were open before the tree is rebuilt
	{
		if (m_tree->IsExpanded(item))
			m_expanded.insert(relative);
		else
			m_expanded.erase(relative);
	}
	m_tree->DeleteAllItems();
	m_paths.clear();
	m_items.clear();
	m_folders.clear();
	m_topFolders.clear();

	const auto root = m_tree->GetRootItem();
	std::vector<fs::path> favorites;
	for (const auto& path : m_listing)
		if (m_settings.favorites.count(path))
			favorites.push_back(path);
	if (!favorites.empty())
	{
		const auto group = m_tree->AppendItem(root, L"★ " + _("Favorites"));
		m_topFolders.push_back(group);
		for (const auto& path : favorites)
		{
			const auto relative = path.lexically_relative(m_root);
			wxString label = wxHelper::FromPath(path.filename());
			if (relative.has_parent_path())
				label += "  (" + wxHelper::FromPath(relative.parent_path()) + ")";
			AddScript(group, path, label);
		}
		m_tree->Expand(group);
	}
	// Folders before files at each level, as in Dolphin's script tree.
	for (const auto& path : m_listing)
	{
		const auto relative = path.lexically_relative(m_root);
		if (relative.has_parent_path())
			FolderItem(relative.parent_path());
	}
	for (const auto& path : m_listing)
	{
		const auto relative = path.lexically_relative(m_root);
		const auto parent = relative.has_parent_path() ? FolderItem(relative.parent_path()) : root;
		AddScript(parent, path, wxHelper::FromPath(path.filename()));
	}
	if (m_listing.empty())
		m_status->SetLabel(_("No scripts found here. Choose the folder that holds your .py scripts."));
	RefreshState();
}

wxTreeListItem ScriptingWindow::FolderItem(const fs::path& relative)
{
	if (auto it = m_folders.find(relative); it != m_folders.end())
		return it->second;
	const auto parent = relative.has_parent_path() ? FolderItem(relative.parent_path()) : m_tree->GetRootItem();
	const auto item = m_tree->AppendItem(parent, wxHelper::FromPath(relative.filename()));
	if (!relative.has_parent_path())
		m_topFolders.push_back(item);
	if (m_expanded.count(relative)) // folders (e.g. probes/) start collapsed so the list stays short
		m_tree->Expand(item);
	m_folders.emplace(relative, item);
	return item;
}

void ScriptingWindow::AddScript(wxTreeListItem parent, const fs::path& path, const wxString& label)
{
	const auto item = m_tree->AppendItem(parent, label);
	m_tree->SetItemText(item, kColumnFavorite, m_settings.favorites.count(path) ? L"★" : L"");
	m_paths.emplace(item.GetID(), path);
	m_items.emplace(path, item);
}

fs::path ScriptingWindow::PathOf(wxTreeListItem item) const
{
	if (!item.IsOk())
		return {};
	const auto it = m_paths.find(item.GetID());
	return it == m_paths.end() ? fs::path() : it->second;
}

fs::path ScriptingWindow::Selected() const
{
	return PathOf(m_tree->GetSelection());
}

void ScriptingWindow::SetScriptEnabled(const fs::path& path, bool enabled)
{
	Scripting::SetEnabled(path, enabled);
	RefreshState();
}

void ScriptingWindow::ToggleFavorite(const fs::path& path)
{
	if (!m_settings.favorites.erase(path))
		m_settings.favorites.insert(path);
	SaveSettings(m_settings);
	Rebuild();
}

void ScriptingWindow::ChooseFolder()
{
	wxDirDialog dialog(this, _("Choose the folder that holds your Python scripts"), wxHelper::FromPath(m_root),
		wxDD_DEFAULT_STYLE | wxDD_DIR_MUST_EXIST);
	if (dialog.ShowModal() != wxID_OK)
		return;
	m_settings.folder = wxHelper::MakeFSPath(dialog.GetPath());
	SaveSettings(m_settings);
	// Packages beside the scripts (such as ww) become importable from this folder.
	Scripting::Initialize(m_settings.folder);
	Rebuild();
}

void ScriptingWindow::ShowMenu(wxTreeListItem item)
{
	const auto path = PathOf(item);
	if (path.empty())
		return;
	m_tree->Select(item);
	const bool enabled = Scripting::IsEnabled(path);
	enum
	{
		kToggle = wxID_HIGHEST + 1,
		kRestart,
		kFavorite,
		kReveal,
		kCopyPath,
	};
	wxMenu menu;
	menu.Append(kToggle, enabled ? _("Disable") : _("Enable"));
	menu.Append(kRestart, _("Restart"));
	menu.Append(kFavorite, m_settings.favorites.count(path) ? _("Remove favorite") : _("Add favorite"));
	menu.AppendSeparator();
	menu.Append(kReveal, _("Show in folder"));
	menu.Append(kCopyPath, _("Copy path"));
	switch (GetPopupMenuSelectionFromUser(menu))
	{
	case kToggle: SetScriptEnabled(path, !enabled); break;
	case kRestart: Scripting::Restart(path); break;
	case kFavorite: ToggleFavorite(path); break;
	case kReveal: wxLaunchDefaultApplication(wxHelper::FromPath(path.parent_path())); break;
	case kCopyPath:
		if (wxTheClipboard->Open())
		{
			wxTheClipboard->SetData(new wxTextDataObject(wxHelper::FromPath(path)));
			wxTheClipboard->Close();
		}
		break;
	default: break;
	}
}

void ScriptingWindow::CollectScripts(wxTreeListItem folder, std::vector<fs::path>& scripts) const
{
	for (auto child = m_tree->GetFirstChild(folder); child.IsOk(); child = m_tree->GetNextSibling(child))
	{
		if (const auto path = PathOf(child); !path.empty())
			scripts.push_back(path);
		else
			CollectScripts(child, scripts);
	}
}

wxCheckBoxState ScriptingWindow::RefreshFolder(wxTreeListItem folder)
{
	bool any = false, all = true;
	for (auto child = m_tree->GetFirstChild(folder); child.IsOk(); child = m_tree->GetNextSibling(child))
	{
		const auto state = PathOf(child).empty() ? RefreshFolder(child) : m_tree->GetCheckedState(child);
		any |= state != wxCHK_UNCHECKED;
		all &= state == wxCHK_CHECKED;
	}
	const auto state = all && any ? wxCHK_CHECKED : any ? wxCHK_UNDETERMINED : wxCHK_UNCHECKED;
	if (m_tree->GetCheckedState(folder) != state)
		m_tree->CheckItem(folder, state);
	return state;
}

void ScriptingWindow::RefreshState()
{
	std::map<fs::path, uint64_t> enabled;
	for (const auto& [path, id] : Scripting::GetEnabled())
		enabled.emplace(path, id);
	std::map<uint64_t, Scripting::ScriptStatus> statuses;
	for (auto& status : Scripting::GetScripts())
		statuses.emplace(status.id, std::move(status));
	for (const auto& [path, item] : m_items)
	{
		const auto it = enabled.find(path);
		const auto checked = it != enabled.end() ? wxCHK_CHECKED : wxCHK_UNCHECKED;
		if (m_tree->GetCheckedState(item) != checked)
			m_tree->CheckItem(item, checked);
		wxString state;
		if (it != enabled.end())
		{
			if (const auto status = statuses.find(it->second); status != statuses.end())
			{
				state = wxString::FromUTF8(status->second.state);
				if (!status->second.error.empty())
					state += ": " + wxString::FromUTF8(FirstLine(status->second.error));
				else if (status->second.state == "queued")
					state = _("waiting for a game");
			}
		}
		if (m_tree->GetItemText(item, kColumnState) != state)
			m_tree->SetItemText(item, kColumnState, state);
	}
	for (const auto& folder : m_topFolders)
		RefreshFolder(folder);

	if (!m_listing.empty())
		m_status->SetLabel(GuestMemory::IsTitleActive()
			? wxString::Format(_("%d enabled. Tick a script to run it; it restarts with each game until unticked."), static_cast<int>(enabled.size()))
			: wxString::Format(_("%d enabled. Ticked scripts start when a game launches."), static_cast<int>(enabled.size())));
	for (const auto& line : Scripting::DrainLog())
		m_log->AppendText(wxString::FromUTF8(line));
	// Keep the UI log bounded during long recording and inspection sessions.
	if (m_log->GetLastPosition() > 256 * 1024)
		m_log->Remove(0, m_log->GetLastPosition() - 192 * 1024);
	if (++m_ticks % 8 == 0)
		RescanIfChanged();
}

void ScriptingWindow::RescanIfChanged()
{
	if (ScriptDirectory() != m_root || ListScripts(m_root) != m_listing)
		Rebuild();
}
