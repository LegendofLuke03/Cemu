#pragma once

#include "wxgui/MemoryEngineValue.h"

#include <wx/colour.h>
#include <wx/frame.h>
#include <wx/listbase.h>
#include <wx/timer.h>
#include <cstdint>
#include <string>
#include <vector>

class wxButton;
class wxCheckBox;
class wxChoice;
class wxGauge;
class wxGrid;
class wxListCtrl;
class wxNotebook;
class wxPanel;
class wxStaticText;
class wxTextCtrl;

class MemoryEngineWindow final : public wxFrame
{
public:
	explicit MemoryEngineWindow(wxWindow* parent);
	~MemoryEngineWindow() override;

private:
	struct Watch
	{
		std::string label, expression, type, saved;
		bool frozen = false;                 // write the saved value on every refresh
		// Last read (display only; never exported).
		std::string resolved, live;
		bool valid = false;
		MemoryEngineValue::Flash flash;
	};
	// Find: a stretch of guest memory, its stored previous values, and (snapshot scans) which aligned
	// slots are still candidates. own: bytes whose slots belong to this block; bytes may extend past
	// it so values that straddle the block end can still be compared.
	struct ScanBlock
	{
		uint32_t base{};
		uint32_t own{};
		std::vector<uint8_t> bytes;
		std::vector<uint64_t> bits;
		uint64_t count{};
	};
	struct Segment
	{
		uint32_t address{};
		uint64_t size{};
	};
	enum class ScanPhase { Idle, First, FirstSnapshot, Next, NextBlocks };
	struct NamedRegion
	{
		uint32_t address{};
		uint64_t size{};
		std::string name;
	};

	void BuildHex(wxPanel* panel);
	void BuildWatches(wxPanel* panel);
	void BuildSearch(wxPanel* panel);
	void FitHexRows();
	void RefreshMemory(bool read = true);
	void PaintByte(size_t index);
	void ShowByteValues(uint32_t address);
	void RefreshRegions();
	void Navigate(uint32_t address);
	void Move(int64_t delta);
	bool Resolve(const std::string& expression, uint32_t& address, std::string& error) const;
	bool ReadValue(const std::string& expression, const std::string& type, uint32_t& address, std::string& value, bool hex = false) const;
	void ShowError(const std::string& error);
	void CopyText(const wxString& text);
	wxItemAttr* FlashAttr(const MemoryEngineValue::Flash& flash);

	// Watches
	void RefreshWatches(bool read = true);
	void WatchesChanged(bool save = true);
	void SelectWatch(long index);
	std::vector<long> SelectedWatches() const;
	void WatchMenu(long index);
	void EditLiveValue(long index);
	void EditChain(long index);
	void WriteSaved(const std::vector<long>& indices, bool quiet);
	void ImportWatches();
	void ExportWatches();
	std::vector<Watch> ParseWatches(const std::string& json) const;
	std::string WatchesJson() const;
	void LoadWatchFile();
	void SaveWatchFile();

	// Find
	void ScanTypeChanged();
	void FirstScan();
	void NextScan();
	void ClearScan();
	void ScanStep();
	void FinishScan(const wxString& reason, bool cancelled = false);
	void StartScan(ScanPhase phase, const wxString& status);
	void ShowResults();
	void AddResults(bool all);
	size_t ResultCount() const;
	bool Result(size_t index, uint32_t& address, const uint8_t*& previous) const;
	wxString RegionName(uint32_t address) const;
	void Store(std::vector<uint32_t>& addresses, std::vector<uint8_t>& previous, uint32_t address, const uint8_t* bytes, size_t available);

	wxTimer m_refreshTimer, m_searchTimer;
	wxNotebook* m_notebook{};
	wxTextCtrl *m_address{}, *m_value{}, *m_watchLabel{}, *m_watchExpression{}, *m_watchSaved{};
	wxTextCtrl *m_searchStart{}, *m_searchEnd{}, *m_searchValue{}, *m_searchValue2{};
	wxChoice *m_regions{}, *m_type{}, *m_watchType{}, *m_searchType{}, *m_scanKind{}, *m_align{};
	wxCheckBox *m_autoRefresh{}, *m_watchHex{}, *m_searchHex{};
	wxGrid* m_hex{};
	wxListCtrl *m_watchList{}, *m_results{};
	wxGauge* m_progress{};
	wxButton *m_firstScan{}, *m_nextScan{}, *m_cancel{};
	wxStaticText* m_scanSummary{};
	uint32_t m_viewAddress = 0x10000000;
	std::vector<uint32_t> m_regionAddresses;
	std::vector<NamedRegion> m_regionNames;
	std::vector<Watch> m_watches;
	unsigned m_refreshCount{};
	bool m_loadingWatches{};

	// Find state. Explicit results: m_matches + m_previous (width bytes each). Snapshot results
	// (unknown initial value until few enough remain): m_blocks. m_display: the rows listed for
	// snapshot results (the first MaxListedSnapshot candidates).
	ScanPhase m_phase = ScanPhase::Idle;
	MemoryEngineValue::Criteria m_criteria;
	std::string m_resultType;
	size_t m_width{};
	uint32_t m_resultAlign = 1;
	bool m_hasResults{};
	std::vector<uint32_t> m_matches, m_newMatches, m_display;
	std::vector<uint8_t> m_previous, m_newPrevious;
	std::vector<ScanBlock> m_blocks, m_newBlocks;
	uint64_t m_blockTotal{};
	std::vector<Segment> m_segments;
	size_t m_segmentIndex{}, m_cursor{};
	uint64_t m_segmentOffset{}, m_workTotal{}, m_workDone{};
	bool m_overflow{};

	// Hex grid: rows fill the window; the bytes, validity and flash of the last read, by cell.
	int m_rows = 16;
	uint32_t m_shownAddress{};
	bool m_shown{};
	std::vector<uint8_t> m_bytes, m_valid;
	std::vector<MemoryEngineValue::Flash> m_flash;
	int m_wheel{};
	wxColour m_cellBg, m_cellText, m_dimText;
	wxItemAttr m_flashAttr;
};
