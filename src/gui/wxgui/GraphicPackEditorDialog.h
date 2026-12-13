#pragma once

#include <functional>
#include <vector>

#include <wx/dialog.h>

#include "Cafe/GraphicPack/GraphicPack2.h"

class wxButton;
class wxCheckBox;
class wxChoice;
class wxListBox;
class wxStaticText;
class wxTextCtrl;

class GraphicPackEditorDialog : public wxDialog
{
public:
	using ReloadCallback = std::function<void(bool rulesModified)>;

	GraphicPackEditorDialog(wxWindow* parent, fs::path packDir, GraphicPackPtr graphicPack = nullptr, ReloadCallback onReload = {});
	~GraphicPackEditorDialog() override = default;

	bool WasModified() const { return m_anySaved; }

private:
	void RefreshFileList(const fs::path& selectRelPath = {});
	bool LoadFileIntoEditor(const fs::path& relPath);
	bool SaveCurrentFile();
	bool ConfirmDiscardChanges();
	void SetDirty(bool dirty);
	void UpdateHeaderAndButtons();
	void SetStatusMessage(const wxString& message);

	void OnFileSelected(wxCommandEvent& event);
	void OnTextChanged(wxCommandEvent& event);
	void OnNewFile(wxCommandEvent& event);
	void OnDeleteFile(wxCommandEvent& event);
	void OnOpenFolder(wxCommandEvent& event);
	void OnSave(wxCommandEvent& event);
	void OnSaveAndReload(wxCommandEvent& event);
	void OnRevert(wxCommandEvent& event);
	void OnCloseButton(wxCommandEvent& event);
	void OnCloseWindow(wxCloseEvent& event);

	fs::path m_packDir;
	GraphicPackPtr m_graphicPack;
	ReloadCallback m_onReload;

	std::vector<fs::path> m_relFiles;
	fs::path m_currentRelPath;
	bool m_dirty = false;
	bool m_loading = false;
	bool m_anySaved = false;

	wxListBox* m_fileList = nullptr;
	wxButton* m_newFileBtn = nullptr;
	wxButton* m_deleteFileBtn = nullptr;
	wxButton* m_openFolderBtn = nullptr;

	wxStaticText* m_fileHeader = nullptr;
	wxTextCtrl* m_editor = nullptr;
	wxStaticText* m_statusText = nullptr;

	wxButton* m_saveBtn = nullptr;
	wxButton* m_saveReloadBtn = nullptr;
	wxButton* m_revertBtn = nullptr;
	wxButton* m_closeBtn = nullptr;
};

class NewGraphicPackDialog : public wxDialog
{
public:
	NewGraphicPackDialog(wxWindow* parent, uint64_t defaultTitleId = 0);
	~NewGraphicPackDialog() override = default;

	const fs::path& GetCreatedPackDir() const { return m_createdPackDir; }

private:
	void OnNameChanged(wxCommandEvent& event);
	void OnCreate(wxCommandEvent& event);

	fs::path m_createdPackDir;
	bool m_pathEditedByUser = false;

	wxTextCtrl* m_nameCtrl = nullptr;
	wxTextCtrl* m_pathCtrl = nullptr;
	wxTextCtrl* m_titleIdsCtrl = nullptr;
	wxTextCtrl* m_descriptionCtrl = nullptr;
	wxChoice* m_versionChoice = nullptr;
	wxCheckBox* m_createPatchesCheck = nullptr;
};
