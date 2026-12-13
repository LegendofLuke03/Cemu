#include "wxgui/GraphicPackEditorDialog.h"

#include "config/ActiveSettings.h"
#include "helpers/wxHelpers.h"
#include "wxgui/wxgui.h"
#include "wxHelper.h"

#include <algorithm>
#include <fstream>
#include <sstream>

#include <wx/accel.h>
#include <wx/button.h>
#include <wx/checkbox.h>
#include <wx/choice.h>
#include <wx/listbox.h>
#include <wx/msgdlg.h>
#include <wx/panel.h>
#include <wx/sizer.h>
#include <wx/splitter.h>
#include <wx/statbox.h>
#include <wx/stattext.h>
#include <wx/textctrl.h>
#include <wx/textdlg.h>

#if BOOST_OS_LINUX || BOOST_OS_MACOS || BOOST_OS_BSD
#include "resource/embedded/resources.h"
#endif

namespace
{
constexpr int kMaxEditableFileBytes = 4 * 1024 * 1024;

bool IsSafeRelativePath(const fs::path& relPath)
{
	if (relPath.empty() || relPath.is_absolute())
		return false;
	for (const auto& part : relPath)
	{
		if (part == "..")
			return false;
	}
	return true;
}

std::string SanitizeFolderSegment(std::string_view input)
{
	std::string out;
	out.reserve(input.size());
	for (char ch : input)
	{
		const unsigned char c = static_cast<unsigned char>(ch);
		if (std::isalnum(c) || ch == '_' || ch == '-' || ch == '.')
			out.push_back(ch);
		else if (ch == ' ')
			out.push_back('_');
	}
	while (!out.empty() && (out.front() == '.' || out.front() == '_'))
		out.erase(out.begin());
	while (!out.empty() && (out.back() == '.' || out.back() == '_'))
		out.pop_back();
	return out.empty() ? std::string("CustomPack") : out;
}

bool ReadTextFile(const fs::path& path, std::string& outText, wxString& outError)
{
	std::error_code ec;
	const auto fileSize = fs::file_size(path, ec);
	if (!ec && fileSize > kMaxEditableFileBytes)
	{
		outError = _("File is too large to open in the built-in editor (> 4 MB).");
		return false;
	}

	std::ifstream file(path, std::ios::binary);
	if (!file.is_open())
	{
		outError = _("Failed to open file for reading.");
		return false;
	}

	std::ostringstream ss;
	ss << file.rdbuf();
	outText = ss.str();
	return true;
}

bool WriteTextFile(const fs::path& path, const std::string& content, wxString& outError)
{
	std::error_code ec;
	if (!path.parent_path().empty())
		fs::create_directories(path.parent_path(), ec);
	if (ec)
	{
		outError = _("Failed to create parent directory.");
		return false;
	}

	std::ofstream file(path, std::ios::binary | std::ios::trunc);
	if (!file.is_open())
	{
		outError = _("Failed to open file for writing.");
		return false;
	}

	file.write(content.data(), static_cast<std::streamsize>(content.size()));
	if (!file.good())
	{
		outError = _("Failed while writing file contents.");
		return false;
	}
	return true;
}

int FileSortRank(const fs::path& relPath)
{
	const std::string s = _pathToUtf8(relPath.generic_wstring());
	if (boost::iequals(s, "rules.txt"))
		return 0;
	if (boost::iequals(s, "patches.txt"))
		return 1;
	return 2;
}
} // namespace

GraphicPackEditorDialog::GraphicPackEditorDialog(wxWindow* parent, fs::path packDir, GraphicPackPtr graphicPack, ReloadCallback onReload)
	: wxDialog(parent, wxID_ANY, _("Graphic Pack Editor"), wxDefaultPosition, wxSize(960, 640), wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER | wxMAXIMIZE_BOX)
	, m_packDir(std::move(packDir))
	, m_graphicPack(std::move(graphicPack))
	, m_onReload(std::move(onReload))
{
	SetIcon(wxICON(X_BOX));
	SetMinSize(wxSize(680, 460));

	if (m_graphicPack)
		SetTitle(formatWxString(_("Graphic Pack Editor - {}"), m_graphicPack->GetName()));

	auto* mainSizer = new wxBoxSizer(wxVERTICAL);

	auto* splitter = new wxSplitterWindow(this, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxSP_3D | wxSP_LIVE_UPDATE);
	splitter->SetMinimumPaneSize(180);

	// Left panel: files in the graphic pack directory
	auto* leftPanel = new wxPanel(splitter);
	{
		auto* leftSizer = new wxBoxSizer(wxVERTICAL);

		auto* filesLabel = new wxStaticText(leftPanel, wxID_ANY, _("Pack files"));
		leftSizer->Add(filesLabel, 0, wxLEFT | wxRIGHT | wxTOP, 6);

		m_fileList = new wxListBox(leftPanel, wxID_ANY, wxDefaultPosition, wxDefaultSize, 0, nullptr, wxLB_SINGLE);
		m_fileList->Bind(wxEVT_LISTBOX, &GraphicPackEditorDialog::OnFileSelected, this);
		leftSizer->Add(m_fileList, 1, wxEXPAND | wxALL, 6);

		auto* fileBtnSizer = new wxBoxSizer(wxHORIZONTAL);
		m_newFileBtn = new wxButton(leftPanel, wxID_ANY, _("New file..."));
		m_newFileBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnNewFile, this);
		fileBtnSizer->Add(m_newFileBtn, 1, wxRIGHT, 4);

		m_deleteFileBtn = new wxButton(leftPanel, wxID_ANY, _("Delete"));
		m_deleteFileBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnDeleteFile, this);
		fileBtnSizer->Add(m_deleteFileBtn, 1, wxLEFT, 4);
		leftSizer->Add(fileBtnSizer, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 6);

		m_openFolderBtn = new wxButton(leftPanel, wxID_ANY, _("Open pack folder"));
		m_openFolderBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnOpenFolder, this);
		leftSizer->Add(m_openFolderBtn, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 6);

		leftPanel->SetSizer(leftSizer);
	}

	// Right panel: code editor + actions
	auto* rightPanel = new wxPanel(splitter);
	{
		auto* rightSizer = new wxBoxSizer(wxVERTICAL);

		m_fileHeader = new wxStaticText(rightPanel, wxID_ANY, _("No file selected"));
		rightSizer->Add(m_fileHeader, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, 6);

		m_editor = new wxTextCtrl(
			rightPanel,
			wxID_ANY,
			wxEmptyString,
			wxDefaultPosition,
			wxDefaultSize,
			wxTE_MULTILINE | wxTE_RICH2 | wxTE_PROCESS_TAB | wxHSCROLL | wxTE_DONTWRAP);
		m_editor->SetFont(wxFont(wxFontInfo(10).Family(wxFONTFAMILY_TELETYPE)));
		m_editor->Bind(wxEVT_TEXT, &GraphicPackEditorDialog::OnTextChanged, this);
		rightSizer->Add(m_editor, 1, wxEXPAND | wxALL, 6);

		auto* actionSizer = new wxBoxSizer(wxHORIZONTAL);
		m_saveBtn = new wxButton(rightPanel, wxID_SAVE, _("Save"));
		m_saveBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnSave, this);
		actionSizer->Add(m_saveBtn, 0, wxRIGHT, 6);

		m_saveReloadBtn = new wxButton(rightPanel, wxID_ANY, _("Save && Reload"));
		m_saveReloadBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnSaveAndReload, this);
		actionSizer->Add(m_saveReloadBtn, 0, wxRIGHT, 6);

		m_revertBtn = new wxButton(rightPanel, wxID_REVERT_TO_SAVED, _("Revert"));
		m_revertBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnRevert, this);
		actionSizer->Add(m_revertBtn, 0, wxRIGHT, 6);

		actionSizer->AddStretchSpacer(1);

		m_closeBtn = new wxButton(rightPanel, wxID_CLOSE, _("Close"));
		m_closeBtn->Bind(wxEVT_BUTTON, &GraphicPackEditorDialog::OnCloseButton, this);
		actionSizer->Add(m_closeBtn, 0);

		rightSizer->Add(actionSizer, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 6);
		rightPanel->SetSizer(rightSizer);
	}

	splitter->SplitVertically(leftPanel, rightPanel, 240);
	mainSizer->Add(splitter, 1, wxEXPAND);

	m_statusText = new wxStaticText(this, wxID_ANY, wxString::FromUTF8(_pathToUtf8(m_packDir)));
	mainSizer->Add(m_statusText, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 6);

	SetSizer(mainSizer);
	CentreOnParent();

	wxAcceleratorEntry entries[1];
	entries[0].Set(wxACCEL_CTRL, static_cast<int>('S'), wxID_SAVE);
	SetAcceleratorTable(wxAcceleratorTable(1, entries));

	Bind(wxEVT_CLOSE_WINDOW, &GraphicPackEditorDialog::OnCloseWindow, this);

	RefreshFileList("rules.txt");
	UpdateHeaderAndButtons();
}

void GraphicPackEditorDialog::RefreshFileList(const fs::path& selectRelPath)
{
	m_relFiles.clear();
	m_fileList->Clear();

	std::error_code ec;
	for (fs::recursive_directory_iterator it(m_packDir, ec); it != end(it); it.increment(ec))
	{
		if (ec)
			break;
		if (!it->is_regular_file(ec))
			continue;
		fs::path rel = fs::relative(it->path(), m_packDir, ec);
		if (!ec && IsSafeRelativePath(rel))
			m_relFiles.emplace_back(rel.lexically_normal());
	}

	std::sort(m_relFiles.begin(), m_relFiles.end(), [](const fs::path& a, const fs::path& b) {
		const int rankA = FileSortRank(a);
		const int rankB = FileSortRank(b);
		if (rankA != rankB)
			return rankA < rankB;
		return _pathToUtf8(a.generic_wstring()) < _pathToUtf8(b.generic_wstring());
	});

	int selectIdx = wxNOT_FOUND;
	for (size_t i = 0; i < m_relFiles.size(); ++i)
	{
		const std::string display = _pathToUtf8(m_relFiles[i].generic_wstring());
		m_fileList->Append(wxString::FromUTF8(display));
		if (!selectRelPath.empty() && m_relFiles[i] == selectRelPath.lexically_normal())
			selectIdx = static_cast<int>(i);
	}

	if (selectIdx == wxNOT_FOUND && !m_relFiles.empty())
		selectIdx = 0;

	if (selectIdx != wxNOT_FOUND)
	{
		m_fileList->SetSelection(selectIdx);
		LoadFileIntoEditor(m_relFiles[selectIdx]);
	}
	else
	{
		m_currentRelPath.clear();
		m_loading = true;
		m_editor->Clear();
		m_editor->Disable();
		m_loading = false;
		SetDirty(false);
	}
}

bool GraphicPackEditorDialog::LoadFileIntoEditor(const fs::path& relPath)
{
	if (!IsSafeRelativePath(relPath))
		return false;

	std::string content;
	wxString errorMsg;
	if (!ReadTextFile(m_packDir / relPath, content, errorMsg))
	{
		wxMessageBox(errorMsg, _("Error"), wxOK | wxICON_ERROR, this);
		return false;
	}

	m_loading = true;
	m_currentRelPath = relPath.lexically_normal();
	m_editor->Enable();
	m_editor->ChangeValue(wxString::FromUTF8(content));
	m_editor->SetInsertionPoint(0);
	m_loading = false;

	SetDirty(false);
	SetStatusMessage(formatWxString(_("Loaded {}"), _pathToUtf8(m_currentRelPath.generic_wstring())));
	return true;
}

bool GraphicPackEditorDialog::SaveCurrentFile()
{
	if (m_currentRelPath.empty())
		return true;

	const std::string content = m_editor->GetValue().utf8_string();
	wxString errorMsg;
	if (!WriteTextFile(m_packDir / m_currentRelPath, content, errorMsg))
	{
		wxMessageBox(errorMsg, _("Save Failed"), wxOK | wxICON_ERROR, this);
		return false;
	}

	m_anySaved = true;
	SetDirty(false);
	SetStatusMessage(formatWxString(_("Saved {}"), _pathToUtf8(m_currentRelPath.generic_wstring())));
	return true;
}

bool GraphicPackEditorDialog::ConfirmDiscardChanges()
{
	if (!m_dirty)
		return true;

	const wxString prompt = formatWxString(_("Save changes to {} before continuing?"), _pathToUtf8(m_currentRelPath.generic_wstring()));
	const int res = wxMessageBox(prompt, _("Unsaved Changes"), wxYES_NO | wxCANCEL | wxICON_QUESTION, this);
	if (res == wxCANCEL)
		return false;
	if (res == wxYES)
		return SaveCurrentFile();
	return true;
}

void GraphicPackEditorDialog::SetDirty(bool dirty)
{
	m_dirty = dirty;
	UpdateHeaderAndButtons();
}

void GraphicPackEditorDialog::UpdateHeaderAndButtons()
{
	if (m_currentRelPath.empty())
	{
		m_fileHeader->SetLabel(_("No file selected"));
	}
	else
	{
		const std::string relStr = _pathToUtf8(m_currentRelPath.generic_wstring());
		m_fileHeader->SetLabel(m_dirty ? formatWxString("{} *", relStr) : wxString::FromUTF8(relStr));
	}

	const bool hasFile = !m_currentRelPath.empty();
	const bool isRules = hasFile && boost::iequals(_pathToUtf8(m_currentRelPath.generic_wstring()), "rules.txt");

	m_saveBtn->Enable(hasFile && m_dirty);
	m_saveReloadBtn->Enable(hasFile);
	m_revertBtn->Enable(hasFile && m_dirty);
	m_deleteFileBtn->Enable(hasFile && !isRules);
}

void GraphicPackEditorDialog::SetStatusMessage(const wxString& message)
{
	m_statusText->SetLabel(message);
}

void GraphicPackEditorDialog::OnFileSelected(wxCommandEvent& event)
{
	const int sel = m_fileList->GetSelection();
	if (sel == wxNOT_FOUND || sel < 0 || static_cast<size_t>(sel) >= m_relFiles.size())
		return;

	const fs::path targetRel = m_relFiles[sel];
	if (targetRel == m_currentRelPath)
		return;

	if (!ConfirmDiscardChanges())
	{
		// Restore previous selection
		for (size_t i = 0; i < m_relFiles.size(); ++i)
		{
			if (m_relFiles[i] == m_currentRelPath)
			{
				m_fileList->SetSelection(static_cast<int>(i));
				break;
			}
		}
		return;
	}

	LoadFileIntoEditor(targetRel);
}

void GraphicPackEditorDialog::OnTextChanged(wxCommandEvent& event)
{
	if (m_loading)
		return;
	if (!m_dirty)
		SetDirty(true);
}

void GraphicPackEditorDialog::OnNewFile(wxCommandEvent& event)
{
	if (!ConfirmDiscardChanges())
		return;

	wxTextEntryDialog dlg(
		this,
		_("Enter a relative file path inside the graphic pack (e.g. patches.txt or shaders/custom.glsl):"),
		_("New Graphic Pack File"),
		"patches.txt");
	if (dlg.ShowModal() != wxID_OK)
		return;

	fs::path relPath = _utf8ToPath(dlg.GetValue().utf8_string()).lexically_normal();
	if (!IsSafeRelativePath(relPath))
	{
		wxMessageBox(_("Please enter a valid relative file path within the graphic pack folder."), _("Invalid Path"), wxOK | wxICON_WARNING, this);
		return;
	}

	const fs::path fullPath = m_packDir / relPath;
	std::error_code ec;
	if (fs::exists(fullPath, ec))
	{
		wxMessageBox(_("A file with that path already exists."), _("File Exists"), wxOK | wxICON_INFORMATION, this);
		RefreshFileList(relPath);
		return;
	}

	std::string initialContent;
	if (boost::iequals(_pathToUtf8(relPath.filename().generic_wstring()), "patches.txt"))
	{
		initialContent =
			"[Default]\n"
			"; moduleMatches = 0x00000000\n"
			"; 0x02000000 = nop\n";
	}

	wxString errorMsg;
	if (!WriteTextFile(fullPath, initialContent, errorMsg))
	{
		wxMessageBox(errorMsg, _("Create File Failed"), wxOK | wxICON_ERROR, this);
		return;
	}

	m_anySaved = true;
	RefreshFileList(relPath);
	SetStatusMessage(formatWxString(_("Created {}"), _pathToUtf8(relPath.generic_wstring())));
}

void GraphicPackEditorDialog::OnDeleteFile(wxCommandEvent& event)
{
	if (m_currentRelPath.empty())
		return;

	const std::string relStr = _pathToUtf8(m_currentRelPath.generic_wstring());
	if (boost::iequals(relStr, "rules.txt"))
	{
		wxMessageBox(_("rules.txt cannot be deleted because it defines the graphic pack."), _("Cannot Delete"), wxOK | wxICON_INFORMATION, this);
		return;
	}

	if (wxMessageBox(formatWxString(_("Delete {} from disk?"), relStr), _("Confirm Delete"), wxYES_NO | wxICON_WARNING, this) != wxYES)
		return;

	std::error_code ec;
	if (!fs::remove(m_packDir / m_currentRelPath, ec) || ec)
	{
		wxMessageBox(_("Failed to delete the selected file."), _("Delete Failed"), wxOK | wxICON_ERROR, this);
		return;
	}

	m_anySaved = true;
	SetDirty(false);
	RefreshFileList("rules.txt");
	SetStatusMessage(formatWxString(_("Deleted {}"), relStr));
}

void GraphicPackEditorDialog::OnOpenFolder(wxCommandEvent& event)
{
	wxLaunchDefaultApplication(wxString::FromUTF8(_pathToUtf8(m_packDir)));
}

void GraphicPackEditorDialog::OnSave(wxCommandEvent& event)
{
	SaveCurrentFile();
}

void GraphicPackEditorDialog::OnSaveAndReload(wxCommandEvent& event)
{
	const bool rulesModified = boost::iequals(_pathToUtf8(m_currentRelPath.generic_wstring()), "rules.txt");
	if (m_dirty && !SaveCurrentFile())
		return;

	if (m_onReload)
		m_onReload(rulesModified);

	SetStatusMessage(_("Saved and reloaded graphic pack."));
}

void GraphicPackEditorDialog::OnRevert(wxCommandEvent& event)
{
	if (!m_dirty || m_currentRelPath.empty())
		return;

	if (wxMessageBox(_("Discard unsaved changes and reload from disk?"), _("Revert File"), wxYES_NO | wxICON_QUESTION, this) == wxYES)
		LoadFileIntoEditor(m_currentRelPath);
}

void GraphicPackEditorDialog::OnCloseButton(wxCommandEvent& event)
{
	Close();
}

void GraphicPackEditorDialog::OnCloseWindow(wxCloseEvent& event)
{
	if (event.CanVeto() && !ConfirmDiscardChanges())
	{
		event.Veto();
		return;
	}
	EndModal(m_anySaved ? wxID_OK : wxID_CANCEL);
}

NewGraphicPackDialog::NewGraphicPackDialog(wxWindow* parent, uint64_t defaultTitleId)
	: wxDialog(parent, wxID_ANY, _("New Graphic Pack"), wxDefaultPosition, wxSize(520, 420), wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER)
{
	SetIcon(wxICON(X_BOX));
	SetMinSize(wxSize(440, 360));

	auto* mainSizer = new wxBoxSizer(wxVERTICAL);
	auto* formSizer = new wxFlexGridSizer(2, 8, 8);
	formSizer->AddGrowableCol(1, 1);

	formSizer->Add(new wxStaticText(this, wxID_ANY, _("Name:")), 0, wxALIGN_CENTER_VERTICAL);
	m_nameCtrl = new wxTextCtrl(this, wxID_ANY, _("My Custom Pack"));
	m_nameCtrl->Bind(wxEVT_TEXT, &NewGraphicPackDialog::OnNameChanged, this);
	formSizer->Add(m_nameCtrl, 1, wxEXPAND);

	formSizer->Add(new wxStaticText(this, wxID_ANY, _("Folder / Path:")), 0, wxALIGN_CENTER_VERTICAL);
	m_pathCtrl = new wxTextCtrl(this, wxID_ANY, "Custom/My_Custom_Pack");
	m_pathCtrl->Bind(wxEVT_TEXT, [this](wxCommandEvent& e) {
		m_pathEditedByUser = true;
		e.Skip();
	});
	formSizer->Add(m_pathCtrl, 1, wxEXPAND);

	formSizer->Add(new wxStaticText(this, wxID_ANY, _("Title IDs (hex):")), 0, wxALIGN_CENTER_VERTICAL);
	const wxString defaultTidStr = defaultTitleId != 0
		? wxString::FromUTF8(fmt::format("{:016x}", defaultTitleId))
		: wxString("00050000101C9300, 00050000101C9400, 00050000101C9500");
	m_titleIdsCtrl = new wxTextCtrl(this, wxID_ANY, defaultTidStr);
	formSizer->Add(m_titleIdsCtrl, 1, wxEXPAND);

	formSizer->Add(new wxStaticText(this, wxID_ANY, _("Version:")), 0, wxALIGN_CENTER_VERTICAL);
	m_versionChoice = new wxChoice(this, wxID_ANY);
	m_versionChoice->Append("7");
	m_versionChoice->Append("8");
	m_versionChoice->SetSelection(0);
	formSizer->Add(m_versionChoice, 0);

	formSizer->Add(new wxStaticText(this, wxID_ANY, _("Description:")), 0, wxALIGN_TOP | wxTOP, 4);
	m_descriptionCtrl = new wxTextCtrl(this, wxID_ANY, _("Custom graphic pack."), wxDefaultPosition, wxSize(-1, 80), wxTE_MULTILINE);
	formSizer->Add(m_descriptionCtrl, 1, wxEXPAND);

	mainSizer->Add(formSizer, 1, wxEXPAND | wxALL, 12);

	m_createPatchesCheck = new wxCheckBox(this, wxID_ANY, _("Create starter patches.txt"));
	m_createPatchesCheck->SetValue(true);
	mainSizer->Add(m_createPatchesCheck, 0, wxLEFT | wxRIGHT | wxBOTTOM, 12);

	auto* btnSizer = CreateStdDialogButtonSizer(wxOK | wxCANCEL);
	if (auto* okBtn = wxDynamicCast(FindWindow(wxID_OK), wxButton))
	{
		okBtn->SetLabel(_("Create"));
		okBtn->Bind(wxEVT_BUTTON, &NewGraphicPackDialog::OnCreate, this);
	}
	mainSizer->Add(btnSizer, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 12);

	SetSizer(mainSizer);
	CentreOnParent();
}

void NewGraphicPackDialog::OnNameChanged(wxCommandEvent& event)
{
	if (m_pathEditedByUser)
		return;
	const std::string sanitized = SanitizeFolderSegment(m_nameCtrl->GetValue().utf8_string());
	m_pathCtrl->ChangeValue(wxString::FromUTF8(fmt::format("Custom/{}", sanitized)));
}

void NewGraphicPackDialog::OnCreate(wxCommandEvent& event)
{
	const std::string name = m_nameCtrl->GetValue().utf8_string();
	const std::string relPathStr = m_pathCtrl->GetValue().utf8_string();
	const std::string titleIds = m_titleIdsCtrl->GetValue().utf8_string();
	std::string description = m_descriptionCtrl->GetValue().utf8_string();
	const std::string version = m_versionChoice->GetStringSelection().utf8_string();

	if (name.empty())
	{
		wxMessageBox(_("Please enter a graphic pack name."), _("Missing Name"), wxOK | wxICON_WARNING, this);
		return;
	}

	fs::path relPath = _utf8ToPath(relPathStr).lexically_normal();
	if (!IsSafeRelativePath(relPath))
	{
		wxMessageBox(_("Please enter a valid relative folder path (e.g. Custom/MyPack)."), _("Invalid Path"), wxOK | wxICON_WARNING, this);
		return;
	}

	const fs::path packDir = ActiveSettings::GetUserDataPath("graphicPacks") / relPath;
	std::error_code ec;
	if (fs::exists(packDir / "rules.txt", ec))
	{
		wxMessageBox(_("A graphic pack already exists at that folder path."), _("Already Exists"), wxOK | wxICON_WARNING, this);
		return;
	}

	std::replace(description.begin(), description.end(), '\r', ' ');
	std::replace(description.begin(), description.end(), '\n', ' ');

	std::ostringstream rules;
	rules << "[Definition]\n";
	if (!titleIds.empty())
		rules << "titleIds = " << titleIds << "\n";
	rules << "name = " << name << "\n";
	rules << "path = \"" << _pathToUtf8(relPath.generic_wstring()) << "\"\n";
	rules << "description = " << description << "\n";
	rules << "version = " << (version.empty() ? "7" : version) << "\n";

	wxString errorMsg;
	if (!WriteTextFile(packDir / "rules.txt", rules.str(), errorMsg))
	{
		wxMessageBox(errorMsg, _("Create Failed"), wxOK | wxICON_ERROR, this);
		return;
	}

	if (m_createPatchesCheck->GetValue())
	{
		const std::string patchesTemplate =
			"[Default]\n"
			"; Add memory patches for your game here.\n"
			"; moduleMatches = 0x00000000\n"
			"; 0x02000000 = nop\n";
		if (!WriteTextFile(packDir / "patches.txt", patchesTemplate, errorMsg))
		{
			wxMessageBox(errorMsg, _("Create Failed"), wxOK | wxICON_ERROR, this);
			return;
		}
	}

	m_createdPackDir = packDir;
	EndModal(wxID_OK);
}
