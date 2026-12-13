#include "wxgui/wxgui.h"
#include "wxgui/MemoryEngineWindow.h"
#include "wxgui/MemoryEngineValue.h"
#include "scripting/GuestMemory.h"
#include "config/ActiveSettings.h"

#include <wx/choice.h>
#include <wx/clipbrd.h>
#include <wx/dialog.h>
#include <wx/filedlg.h>
#include <wx/grid.h>
#include <wx/menu.h>
#include <wx/textdlg.h>
#include <rapidjson/document.h>
#include <rapidjson/prettywriter.h>
#include <rapidjson/stringbuffer.h>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <functional>

namespace
{
using MemoryEngineValue::Flash;
using MemoryEngineValue::FlashKind;
using MemoryEngineValue::Scan;
constexpr size_t MaxWatches = 1000;
constexpr size_t MaxResults = 4000000;                       // explicit (address + previous value) results
constexpr uint64_t MaxSnapshotBytes = 512ull * 1024 * 1024;   // unknown initial value: memory copied
constexpr size_t MaxListedSnapshot = 1000;                    // rows listed while results are a snapshot
constexpr uint64_t FirstScanChunk = 1024 * 1024;
constexpr uint64_t SnapshotBlock = 4 * 1024 * 1024;
constexpr size_t NextScanWindow = 64 * 1024;
constexpr auto ScanTickBudget = std::chrono::milliseconds(25);
constexpr int RefreshMs = 100;
constexpr int8_t FlashSteps = 12;            // a change stays lit for about 1.2 s
constexpr int MaxHexRows = 128;
const wxString ValueTypes[] = {"u8", "s8", "u16", "s16", "u32", "s32", "u64", "s64", "f32", "f64", "string", "bytes"};
const wxString Alignments[] = {"1", "2", "4", "8"};
wxString Text(const std::string& value) { return wxString::FromUTF8(value); }
wxString Hex(uint32_t value) { return wxString::Format("%08X", value); }
wxString Count(uint64_t value)
{
	std::string digits = std::to_string(value);
	for (int i = static_cast<int>(digits.size()) - 3; i > 0; i -= 3) digits.insert(static_cast<size_t>(i), ",");
	return Text(digits);
}

// Vivid flash colours, and the text colour that stays readable on each.
wxColour FlashColour(FlashKind kind)
{
	switch (kind)
	{
	case FlashKind::Rose: return wxColour(0x00, 0xE6, 0x76);     // green: value went up
	case FlashKind::Fell: return wxColour(0xFF, 0x17, 0x44);     // red: value went down
	default: return wxColour(0xFF, 0xC4, 0x00);                  // amber: changed (text, bytes)
	}
}
wxColour FlashText(FlashKind kind) { return kind == FlashKind::Fell ? *wxWHITE : *wxBLACK; }
wxColour Blend(const wxColour& from, const wxColour& to, double amount)
{
	auto mix = [amount](int a, int b) { return static_cast<unsigned char>(std::lround(a + (b - a) * amount)); };
	return wxColour(mix(from.Red(), to.Red()), mix(from.Green(), to.Green()), mix(from.Blue(), to.Blue()));
}
// Full colour for the first steps, then an ease-out fade back to the normal background.
double FlashStrength(const Flash& flash)
{
	const double t = static_cast<double>(flash.level) / FlashSteps;
	return t >= 0.75 ? 1.0 : std::sqrt(t / 0.75);
}

wxChoice* TypeChoice(wxWindow* parent)
{
	auto* choice = new wxChoice(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize, std::size(ValueTypes), ValueTypes);
	choice->SetSelection(4);
	return choice;
}
wxButton* Button(wxWindow* parent, wxSizer* sizer, const wxString& label, std::function<void()> action, const wxString& tip = {})
{
	auto* button = new wxButton(parent, wxID_ANY, label, wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
	button->Bind(wxEVT_BUTTON, [action = std::move(action)](wxCommandEvent&) { action(); });
	if (!tip.empty()) button->SetToolTip(tip);
	sizer->Add(button, 0, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	return button;
}
void Label(wxWindow* parent, wxSizer* sizer, const wxString& label)
{
	sizer->Add(new wxStaticText(parent, wxID_ANY, label), 0, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, 3);
}
wxTextCtrl* Field(wxWindow* parent, wxSizer* sizer, const wxString& value, int width, int proportion = 0, long style = 0)
{
	auto* field = new wxTextCtrl(parent, wxID_ANY, value, wxDefaultPosition, wxSize(width, -1), style);
	sizer->Add(field, proportion, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	return field;
}
// Small controls everywhere except the hex grid, which sets its own font and metrics.
void Compact(wxWindow* window)
{
	if (dynamic_cast<wxGrid*>(window)) return;
	// On macOS, changing a pop-up's size variant drops its selection; put it back.
	auto* choice = dynamic_cast<wxChoice*>(window);
	const int selection = choice ? choice->GetSelection() : wxNOT_FOUND;
	window->SetWindowVariant(wxWINDOW_VARIANT_SMALL);
	if (choice && selection != wxNOT_FOUND)
	{
		choice->SetSelection(wxNOT_FOUND);
		choice->SetSelection(selection);
	}
	for (auto* child : window->GetChildren()) Compact(child);
}
void SetCell(wxGrid* grid, int row, int col, const wxString& text)
{
	if (grid->GetCellValue(row, col) != text) grid->SetCellValue(row, col, text);
}
std::string ImportedType(const std::string& type)
{
	static const std::pair<const char*, const char*> names[] = {
		{"int", "s32"}, {"uint", "u32"}, {"float", "f32"}, {"double", "f64"},
		{"int64", "s64"}, {"uint64", "u64"}, {"byte", "s8"}, {"ubyte", "u8"},
		{"halfword", "s16"}, {"ushort", "u16"}, {"string", "string"}, {"aob", "bytes"}};
	for (auto [oldName, newName] : names) if (type == oldName) return newName;
	throw std::invalid_argument("Unsupported imported type: " + type);
}
bool Read32(uint32_t address, uint32_t& value, std::string& error)
{
	uint8_t bytes[4];
	if (!GuestMemory::Read(address, bytes, 4, error)) return false;
	value = (uint32_t{bytes[0]} << 24) | (uint32_t{bytes[1]} << 16) | (uint32_t{bytes[2]} << 8) | bytes[3];
	return true;
}
// A value as text: strings are padded to the 32 bytes Decode shows; integers optionally in hex.
std::string FormatValue(const std::string& type, std::vector<uint8_t> bytes, bool hex)
{
	if (type == "string" && bytes.size() < MemoryEngineValue::Size("string")) bytes.resize(MemoryEngineValue::Size("string"), 0);
	if (type == "bytes") return MemoryEngineValue::Decode("bytes", bytes);
	return hex ? MemoryEngineValue::DecodeHex(type, bytes) : MemoryEngineValue::Decode(type, bytes);
}
// Reads a value for display: strings up to 32 bytes (fewer near the end of a region).
bool ReadDisplay(uint32_t address, const std::string& type, size_t width, std::vector<uint8_t>& bytes)
{
	std::string error;
	const size_t wanted = type == "string" ? std::max<size_t>(width, MemoryEngineValue::Size("string")) : width;
	bytes.resize(wanted);
	if (GuestMemory::Read(address, bytes.data(), wanted, error)) return true;
	bytes.resize(width);
	return width < wanted && GuestMemory::Read(address, bytes.data(), width, error);
}

// Report-mode list that asks for its text and colours only for the rows on screen.
class VirtualList final : public wxListCtrl
{
public:
	VirtualList(wxWindow* parent, bool multiple)
		: wxListCtrl(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxLC_REPORT | wxLC_VIRTUAL | (multiple ? 0 : wxLC_SINGLE_SEL)) {}
	std::function<wxString(long, long)> text;
	std::function<wxItemAttr*(long)> attr;

private:
	wxString OnGetItemText(long item, long column) const override { return text ? text(item, column) : wxString(); }
	wxItemAttr* OnGetItemAttr(long item) const override { return attr ? attr(item) : nullptr; }
};

// Multi-level pointer editor: a base address and one offset per level. Each level reads the
// big-endian 32-bit pointer at the previous address and adds its offset; every level's read is
// shown live, so a broken level is easy to spot.
class ChainDialog final : public wxDialog
{
public:
	ChainDialog(wxWindow* parent, const std::string& expression, const std::string& type, bool hex)
		: wxDialog(parent, wxID_ANY, _("Pointer levels"), wxDefaultPosition, wxSize(620, 420), wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER),
		  m_timer(this), m_type(type), m_hex(hex)
	{
		MemoryEngineValue::AddressExpression chain{0x10000000, {}};
		try { chain = MemoryEngineValue::ParseExpression(expression); }
		catch (const std::exception&) {}
		auto* layout = new wxBoxSizer(wxVERTICAL);
		layout->Add(new wxStaticText(this, wxID_ANY,
			_("Each level reads the 32-bit pointer at the previous address, then adds its offset (hex, may be negative).")),
			0, wxALL, 6);
		auto* baseRow = new wxBoxSizer(wxHORIZONTAL);
		Label(this, baseRow, _("Base address"));
		m_base = Field(this, baseRow, Hex(chain.base), 100);
		Button(this, baseRow, _("Add level"), [this] { AddLevel(0); });
		Button(this, baseRow, _("Remove level"), [this] { RemoveLevel(); }, _("Remove the selected level (or the last one)"));
		layout->Add(baseRow, 0, wxEXPAND | wxLEFT | wxRIGHT, 4);
		m_grid = new wxGrid(this, wxID_ANY);
		m_grid->CreateGrid(0, 4);
		m_grid->SetColLabelValue(0, _("Offset"));
		m_grid->SetColLabelValue(1, _("Reads pointer at"));
		m_grid->SetColLabelValue(2, _("Pointer value"));
		m_grid->SetColLabelValue(3, _("Gives address"));
		m_grid->SetColSize(0, 90);
		for (int col = 1; col < 4; ++col) m_grid->SetColSize(col, 130);
		m_grid->SetRowLabelSize(60);
		for (int col = 1; col < 4; ++col)
		{
			auto* readOnly = new wxGridCellAttr;
			readOnly->SetReadOnly();
			m_grid->SetColAttr(col, readOnly);
		}
		for (const auto offset : chain.offsets) AddLevel(offset);
		layout->Add(m_grid, 1, wxEXPAND | wxALL, 4);
		m_result = new wxStaticText(this, wxID_ANY, "");
		layout->Add(m_result, 0, wxEXPAND | wxALL, 6);
		layout->Add(CreateStdDialogButtonSizer(wxOK | wxCANCEL), 0, wxEXPAND | wxALL, 6);
		SetSizer(layout);
		m_base->Bind(wxEVT_TEXT, [this](wxCommandEvent&) { RefreshLevels(); });
		m_grid->Bind(wxEVT_GRID_CELL_CHANGED, [this](wxGridEvent&) { RefreshLevels(); });
		Bind(wxEVT_TIMER, [this](wxTimerEvent&) { RefreshLevels(); });
		Bind(wxEVT_BUTTON, [this](wxCommandEvent& event) {
			std::string error;
			if (!Collect(m_expression, error)) { wxMessageBox(Text(error), _("Pointer levels"), wxOK | wxICON_ERROR, this); return; }
			event.Skip();
		}, wxID_OK);
		m_timer.Start(250);
		RefreshLevels();
	}
	~ChainDialog() override { m_timer.Stop(); }
	const std::string& Expression() const { return m_expression; }

private:
	void AddLevel(int64_t offset)
	{
		m_grid->AppendRows(1);
		const int row = m_grid->GetNumberRows() - 1;
		m_grid->SetRowLabelValue(row, wxString::Format("Level %d", row + 1));
		m_grid->SetCellValue(row, 0, Text(offset < 0 ? "-" + Hex(static_cast<uint32_t>(-offset)).utf8_string() : Hex(static_cast<uint32_t>(offset)).utf8_string()));
		RefreshLevels();
	}
	void RemoveLevel()
	{
		if (!m_grid->GetNumberRows()) return;
		const int row = m_grid->GetGridCursorRow();
		m_grid->DeleteRows(row >= 0 && row < m_grid->GetNumberRows() ? row : m_grid->GetNumberRows() - 1);
		for (int i = 0; i < m_grid->GetNumberRows(); ++i) m_grid->SetRowLabelValue(i, wxString::Format("Level %d", i + 1));
		RefreshLevels();
	}
	bool Collect(std::string& expression, std::string& error) const
	{
		try
		{
			const uint32_t base = MemoryEngineValue::Address(m_base->GetValue().utf8_string());
			std::vector<int64_t> offsets;
			for (int row = 0; row < m_grid->GetNumberRows(); ++row)
			{
				const std::string text = MemoryEngineValue::Trim(m_grid->GetCellValue(row, 0).utf8_string());
				offsets.push_back(text.empty() ? 0 : MemoryEngineValue::Offset(text));
			}
			expression = MemoryEngineValue::FormatExpression(base, offsets);
			MemoryEngineValue::ParseExpression(expression);
			return true;
		}
		catch (const std::exception& e) { error = e.what(); return false; }
	}
	void RefreshLevels()
	{
		if (m_grid->IsCellEditControlShown()) return;
		std::string expression, error;
		if (!Collect(expression, error)) { m_result->SetLabel(Text(error)); return; }
		std::vector<MemoryEngineValue::ChainStep> steps;
		uint32_t address{};
		const bool ok = MemoryEngineValue::WalkChain(MemoryEngineValue::ParseExpression(expression), Read32, steps, address, error);
		for (int row = 0; row < m_grid->GetNumberRows(); ++row)
		{
			const bool reached = static_cast<size_t>(row) < steps.size();
			const auto& step = reached ? steps[row] : MemoryEngineValue::ChainStep{};
			SetCell(m_grid, row, 1, reached ? Hex(step.at) : wxString("--"));
			SetCell(m_grid, row, 2, reached ? (step.read ? Hex(step.pointer) : wxString("??")) : wxString("--"));
			SetCell(m_grid, row, 3, reached ? (step.ok ? Hex(step.target) : Text(step.error)) : wxString("--"));
		}
		wxString text = _("Expression: ") + Text(expression) + "\n";
		if (!ok) text += _("Final address: unresolved (") + Text(error) + ")";
		else
		{
			std::vector<uint8_t> bytes;
			std::string value = "unreadable";
			try
			{
				if (ReadDisplay(address, m_type, MemoryEngineValue::Size(m_type), bytes)) value = FormatValue(m_type, bytes, m_hex);
			}
			catch (const std::exception& e) { value = e.what(); }
			text += _("Final address: ") + Hex(address) + "    " + Text(m_type) + " " + Text(value);
		}
		if (m_result->GetLabel() != text) m_result->SetLabel(text);
	}

	wxTimer m_timer;
	wxTextCtrl* m_base{};
	wxGrid* m_grid{};
	wxStaticText* m_result{};
	std::string m_type, m_expression;
	bool m_hex{};
};
}

MemoryEngineWindow::MemoryEngineWindow(wxWindow* parent)
	: wxFrame(parent, wxID_ANY, _("Memory Engine"), wxDefaultPosition, wxSize(900, 620)),
	  m_refreshTimer(this), m_searchTimer(this)
{
	SetMinSize(wxSize(680, 440));
	CreateStatusBar();
	SetStatusText(_("Wii U guest addresses, big-endian. Green = went up, red = went down, amber = changed."));
	m_notebook = new wxNotebook(this, wxID_ANY);
	auto* hex = new wxPanel(m_notebook);
	auto* watches = new wxPanel(m_notebook);
	auto* search = new wxPanel(m_notebook);
	BuildHex(hex);
	BuildWatches(watches);
	BuildSearch(search);
	m_notebook->AddPage(hex, _("Hex"));
	m_notebook->AddPage(watches, _("Watches"));
	m_notebook->AddPage(search, _("Find"));
	Compact(m_notebook);
	auto* layout = new wxBoxSizer(wxVERTICAL);
	layout->Add(m_notebook, 1, wxEXPAND);
	SetSizer(layout);
	Layout();
	m_notebook->Bind(wxEVT_NOTEBOOK_PAGE_CHANGED, [this](wxBookCtrlEvent& event) {
		event.Skip();
		// Hover tooltips on the grid and lists would follow the pointer everywhere; hints go here instead.
		static const char* const hints[] = {
			"Type or double-click a byte to edit it; scroll to move. Green = went up, red = went down.",
			"Double-click a watch to edit its live value; right-click for pointer levels, freeze, copy and more.",
			"First scan, then narrow with Next scan. Double-click a result to view it; add results to the watch list."};
		if (event.GetSelection() >= 0 && event.GetSelection() < 3) SetStatusText(wxString::FromUTF8(hints[event.GetSelection()]));
		if (event.GetSelection() == 0) RefreshMemory();
		else if (event.GetSelection() == 1) RefreshWatches();
	});
	// One timer drives everything; work is skipped while the window or the page is not visible,
	// except frozen watches, which keep being written while the window exists.
	Bind(wxEVT_TIMER, [this](wxTimerEvent&) {
		std::vector<long> frozen;
		for (size_t i = 0; i < m_watches.size(); ++i) if (m_watches[i].frozen) frozen.push_back(static_cast<long>(i));
		if (!frozen.empty()) WriteSaved(frozen, true);
		if (!IsShownOnScreen() || IsIconized()) return;
		if (++m_refreshCount % 20 == 0) RefreshRegions();
		switch (m_notebook->GetSelection())
		{
		case 0:
			if (!m_hex->IsCellEditControlShown()) RefreshMemory(m_autoRefresh->GetValue());
			break;
		case 1: RefreshWatches(); break;
		case 2:
			if (m_phase == ScanPhase::Idle && m_results->GetItemCount() > 0)
			{
				const long top = std::max(0L, m_results->GetTopItem());
				const long bottom = std::min<long>(m_results->GetItemCount() - 1, top + m_results->GetCountPerPage() + 1);
				m_results->RefreshItems(top, bottom);
			}
			break;
		default: break;
		}
	}, m_refreshTimer.GetId());
	Bind(wxEVT_TIMER, [this](wxTimerEvent&) { ScanStep(); }, m_searchTimer.GetId());
	m_refreshTimer.Start(RefreshMs);
	RefreshRegions();
	RefreshMemory();
	LoadWatchFile();
}

MemoryEngineWindow::~MemoryEngineWindow()
{
	m_refreshTimer.Stop();
	m_searchTimer.Stop();
}

void MemoryEngineWindow::ShowError(const std::string& error)
{
	SetStatusText(Text(error));
	wxMessageBox(Text(error), _("Memory Engine"), wxOK | wxICON_ERROR, this);
}

void MemoryEngineWindow::CopyText(const wxString& text)
{
	if (wxTheClipboard->Open())
	{
		wxTheClipboard->SetData(new wxTextDataObject(text));
		wxTheClipboard->Close();
		SetStatusText(_("Copied ") + text);
	}
}

wxItemAttr* MemoryEngineWindow::FlashAttr(const Flash& flash)
{
	if (flash.level <= 0) return nullptr;
	const wxColour base = wxSystemSettings::GetColour(wxSYS_COLOUR_LISTBOX);
	const double strength = FlashStrength(flash);
	m_flashAttr.SetBackgroundColour(Blend(base, FlashColour(flash.kind), strength));
	m_flashAttr.SetTextColour(strength > 0.5 ? FlashText(flash.kind) : wxSystemSettings::GetColour(wxSYS_COLOUR_LISTBOXTEXT));
	return &m_flashAttr;
}

// ---- Hex ------------------------------------------------------------------------------------

void MemoryEngineWindow::BuildHex(wxPanel* panel)
{
	auto* layout = new wxBoxSizer(wxVERTICAL);
	auto* bar = new wxBoxSizer(wxHORIZONTAL);
	m_address = Field(panel, bar, Hex(m_viewAddress), 80, 0, wxTE_PROCESS_ENTER);
	m_address->SetToolTip(_("Guest address (hex). Enter jumps there; selecting a byte puts its address here for Read/Write."));
	auto go = [this] {
		try { Navigate(MemoryEngineValue::Address(m_address->GetValue().utf8_string())); }
		catch (const std::exception& e) { ShowError(e.what()); }
	};
	m_address->Bind(wxEVT_TEXT_ENTER, [go](wxCommandEvent&) { go(); });
	Button(panel, bar, _("Go"), go);
	Button(panel, bar, wxString::FromUTF8("◀"), [this] { Move(-int64_t{m_rows} * 16); }, _("Previous page (or scroll the grid)"));
	Button(panel, bar, wxString::FromUTF8("▶"), [this] { Move(int64_t{m_rows} * 16); }, _("Next page (or scroll the grid)"));
	m_regions = new wxChoice(panel, wxID_ANY);
	m_regions->SetToolTip(_("Mapped guest regions"));
	m_regions->Bind(wxEVT_CHOICE, [this](wxCommandEvent&) {
		const int selection = m_regions->GetSelection();
		if (selection >= 0 && static_cast<size_t>(selection) < m_regionAddresses.size()) Navigate(m_regionAddresses[selection]);
	});
	bar->Add(m_regions, 1, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	m_autoRefresh = new wxCheckBox(panel, wxID_ANY, _("Live"));
	m_autoRefresh->SetValue(true);
	m_autoRefresh->SetToolTip(_("Re-read the grid every 100 ms (not while a byte is being edited). Pause Cemu for a stable snapshot."));
	bar->Add(m_autoRefresh, 0, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, 4);
	m_type = TypeChoice(panel);
	bar->Add(m_type, 0, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	m_value = Field(panel, bar, "", 110, 0, wxTE_PROCESS_ENTER);
	m_value->SetToolTip(_("Value at the address box. Integers: decimal or 0x hex; bytes: spaced hex; strings: 31 bytes + NUL. Enter writes."));
	auto write = [this] {
		try
		{
			const auto address = MemoryEngineValue::Address(m_address->GetValue().utf8_string());
			const auto bytes = MemoryEngineValue::Encode(m_type->GetStringSelection().utf8_string(), m_value->GetValue().utf8_string());
			std::string error;
			if (!GuestMemory::Write(address, bytes.data(), bytes.size(), error)) throw std::runtime_error(error);
			SetStatusText(_("Wrote value at ") + Hex(address));
			RefreshMemory();
		}
		catch (const std::exception& e) { ShowError(e.what()); }
	};
	m_value->Bind(wxEVT_TEXT_ENTER, [write](wxCommandEvent&) { write(); });
	Button(panel, bar, _("Read"), [this] {
		uint32_t address;
		std::string value;
		if (!ReadValue(m_address->GetValue().utf8_string(), m_type->GetStringSelection().utf8_string(), address, value)) ShowError(value);
		else m_value->ChangeValue(Text(value));
	});
	Button(panel, bar, _("Write"), write);
	layout->Add(bar, 0, wxEXPAND | wxALL, 2);

	m_hex = new wxGrid(panel, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxWANTS_CHARS | wxBORDER_NONE);
	m_hex->CreateGrid(m_rows, 17);
	m_hex->DisableDragRowSize();
	m_hex->DisableDragColSize();
	m_hex->DisableDragGridSize();
	m_hex->ShowScrollbars(wxSHOW_SB_NEVER, wxSHOW_SB_NEVER);
	const wxFont font(wxFontInfo(11).Family(wxFONTFAMILY_TELETYPE));
	m_hex->SetDefaultCellFont(font);
	m_hex->SetLabelFont(font.Bold());
	m_hex->SetDefaultCellAlignment(wxALIGN_CENTRE, wxALIGN_CENTRE);
	wxSize glyph;                                                              // no wxClientDC: wx 3.3 on macOS refuses it
	m_hex->GetTextExtent("0", &glyph.x, &glyph.y, nullptr, nullptr, &font);
	m_hex->SetDefaultRowSize(glyph.y + 3, true);
	m_hex->SetColLabelSize(glyph.y + 4);
	m_hex->SetRowLabelSize(glyph.x * 8 + 10);
	for (int col = 0; col < 16; ++col)
	{
		m_hex->SetColLabelValue(col, wxString::Format("%X", col));
		m_hex->SetColSize(col, glyph.x * 2 + (col % 4 == 3 ? 10 : 6));      // a little gap every 4 bytes
	}
	m_hex->SetColLabelValue(16, "ASCII");
	m_hex->SetColSize(16, glyph.x * 16 + 12);
	auto* ascii = new wxGridCellAttr;
	ascii->SetReadOnly();
	ascii->SetAlignment(wxALIGN_LEFT, wxALIGN_CENTRE);
	m_hex->SetColAttr(16, ascii);
	m_cellBg = m_hex->GetDefaultCellBackgroundColour();
	m_cellText = m_hex->GetDefaultCellTextColour();
	m_dimText = Blend(m_cellText, m_cellBg, 0.6);                             // 00 bytes fade into the background
	m_hex->Bind(wxEVT_GRID_CELL_CHANGED, [this](wxGridEvent& event) {
		if (event.GetCol() >= 16) return;
		try
		{
			const auto value = MemoryEngineValue::Unsigned(m_hex->GetCellValue(event.GetRow(), event.GetCol()).utf8_string(), 16);
			const uint64_t address = uint64_t{m_viewAddress} + event.GetRow() * 16 + event.GetCol();
			if (value > 255 || address > UINT32_MAX) throw std::invalid_argument("Byte or address is out of range");
			const uint8_t byte = static_cast<uint8_t>(value);
			std::string error;
			if (!GuestMemory::Write(static_cast<uint32_t>(address), &byte, 1, error)) throw std::runtime_error(error);
			SetStatusText(_("Wrote byte at ") + Hex(static_cast<uint32_t>(address)));
		}
		catch (const std::exception& e) { ShowError(e.what()); }
		const size_t index = static_cast<size_t>(event.GetRow()) * 16 + event.GetCol();
		if (index < m_bytes.size()) PaintByte(index);                         // the editor left its text in the cell
		RefreshMemory();
	});
	m_hex->Bind(wxEVT_GRID_SELECT_CELL, [this](wxGridEvent& event) {
		event.Skip();
		const uint64_t address = uint64_t{m_viewAddress} + event.GetRow() * 16 + std::min(event.GetCol(), 15);
		if (event.GetCol() >= 16 || address > UINT32_MAX) return;
		m_address->ChangeValue(Hex(static_cast<uint32_t>(address)));
		ShowByteValues(static_cast<uint32_t>(address));
	});
	m_hex->GetGridWindow()->Bind(wxEVT_MOUSEWHEEL, [this](wxMouseEvent& event) {
		if (event.GetWheelAxis() != wxMOUSE_WHEEL_VERTICAL) return;
		// Three rows per notch; trackpads deliver fractions of a notch, so accumulate.
		const int delta = event.GetWheelDelta() > 0 ? event.GetWheelDelta() : 120;
		m_wheel += event.GetWheelRotation() * 3;
		const int rows = m_wheel / delta;
		m_wheel -= rows * delta;
		if (rows) Move(-int64_t{rows} * 16);
	});
	m_hex->Bind(wxEVT_SIZE, [this](wxSizeEvent& event) {
		event.Skip();
		CallAfter([this] { FitHexRows(); });
	});
	layout->Add(m_hex, 1, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 2);
	panel->SetSizer(layout);
}

void MemoryEngineWindow::FitHexRows()
{
	const int available = m_hex->GetClientSize().y - m_hex->GetColLabelSize();
	const int rows = std::clamp(available / std::max(1, m_hex->GetDefaultRowSize()), 1, MaxHexRows);
	if (rows == m_rows) return;
	m_hex->BeginBatch();
	if (rows > m_rows) m_hex->AppendRows(rows - m_rows);
	else m_hex->DeleteRows(rows, m_rows - rows);
	m_hex->EndBatch();
	m_rows = rows;
	RefreshMemory();
}

void MemoryEngineWindow::Navigate(uint32_t address)
{
	m_viewAddress = address;
	m_address->ChangeValue(Hex(address));
	RefreshMemory();
}

void MemoryEngineWindow::Move(int64_t delta)
{
	const int64_t page = int64_t{m_rows} * 16;
	const int64_t target = std::clamp<int64_t>(int64_t{m_viewAddress} + delta, 0, int64_t{UINT32_MAX} + 1 - page);
	if (target != m_viewAddress) Navigate(static_cast<uint32_t>(target));
}

void MemoryEngineWindow::RefreshRegions()
{
	const auto regions = GuestMemory::GetRegions();
	wxArrayString labels;
	std::vector<uint32_t> addresses;
	for (const auto& region : regions)
	{
		labels.Add(Text(region.name) + "  " + Hex(region.address) + wxString::Format("  (%llu KiB)", static_cast<unsigned long long>(region.size / 1024)));
		addresses.push_back(region.address);
	}
	m_regionNames.clear();
	for (const auto& region : regions) m_regionNames.push_back({region.address, region.size, region.name});
	if (m_regions->GetStrings() != labels)
	{
		m_regions->Set(labels);
		m_regionAddresses = std::move(addresses);
	}
}

void MemoryEngineWindow::PaintByte(size_t index)
{
	const int row = static_cast<int>(index / 16), col = static_cast<int>(index % 16);
	const bool valid = m_valid[index] != 0;
	const uint8_t byte = m_bytes[index];
	SetCell(m_hex, row, col, valid ? wxString::Format("%02X", byte) : wxString("??"));
	const Flash& flash = m_flash[index];
	wxColour background = m_cellBg, text = valid && byte ? m_cellText : m_dimText;
	if (flash.level > 0)
	{
		const double strength = FlashStrength(flash);
		background = Blend(m_cellBg, FlashColour(flash.kind), strength);
		if (strength > 0.5) text = FlashText(flash.kind);
	}
	m_hex->SetCellBackgroundColour(row, col, background);
	m_hex->SetCellTextColour(row, col, text);
}

// Reads the visible rows in one call (falling back per row, then per byte, at unmapped edges),
// then touches only the cells whose byte, validity or flash changed. A quiet frame costs one
// memcpy and no grid redraw.
void MemoryEngineWindow::RefreshMemory(bool read)
{
	const size_t size = static_cast<size_t>(m_rows) * 16;
	const bool moved = !m_shown || m_shownAddress != m_viewAddress || m_bytes.size() != size;
	if (moved)
	{
		// Keep what is known about addresses still on screen (scrolling must not flash them).
		std::vector<uint8_t> bytes(size), known(size);
		std::vector<Flash> flash(size);
		const int64_t shift = m_shown ? int64_t{m_viewAddress} - int64_t{m_shownAddress} : INT64_MAX / 2;
		for (size_t i = 0; i < size; ++i)
		{
			const int64_t old = static_cast<int64_t>(i) + shift;
			if (old >= 0 && old < static_cast<int64_t>(m_bytes.size()))
			{
				bytes[i] = m_bytes[old];
				known[i] = m_valid[old];
				flash[i] = m_flash[old];
			}
		}
		m_bytes.swap(bytes);
		m_valid.swap(known);
		m_flash.swap(flash);
		m_shownAddress = m_viewAddress;
		m_shown = true;
		read = true;
	}
	std::vector<uint8_t> current = m_bytes, valid = m_valid;
	if (read)
	{
		std::string error;
		const uint64_t start = m_viewAddress;
		if (start + size - 1 <= UINT32_MAX && GuestMemory::Read(m_viewAddress, current.data(), size, error))
			std::fill(valid.begin(), valid.end(), 1);
		else
			for (size_t row = 0; row < size; row += 16)
			{
				const uint64_t address = start + row;
				if (address + 15 <= UINT32_MAX && GuestMemory::Read(static_cast<uint32_t>(address), current.data() + row, 16, error))
				{
					std::fill_n(valid.begin() + row, 16, 1);
					continue;
				}
				for (size_t i = row; i < row + 16; ++i)
					valid[i] = start + i <= UINT32_MAX && GuestMemory::Read(static_cast<uint32_t>(start + i), &current[i], 1, error);
			}
	}
	std::vector<size_t> dirty;
	std::vector<bool> dirtyRows(m_rows, moved);
	for (size_t i = 0; i < size; ++i)
	{
		const FlashKind change = read && valid[i] && m_valid[i] ? MemoryEngineValue::ByteChange(m_bytes[i], current[i]) : FlashKind::Same;
		const int8_t level = m_flash[i].level;
		MemoryEngineValue::Step(m_flash[i], change, FlashSteps);
		const bool changed = valid[i] != m_valid[i] || (valid[i] && current[i] != m_bytes[i]);
		m_bytes[i] = current[i];
		m_valid[i] = valid[i];
		if (moved || changed || level != m_flash[i].level)
		{
			dirty.push_back(i);
			if (changed) dirtyRows[i / 16] = true;
		}
	}
	if (dirty.empty()) return;
	m_hex->BeginBatch();
	for (const size_t i : dirty) PaintByte(i);
	for (int row = 0; row < m_rows; ++row)
	{
		if (!dirtyRows[row]) continue;
		const uint64_t address = uint64_t{m_viewAddress} + row * 16;
		if (moved) m_hex->SetRowLabelValue(row, address <= UINT32_MAX ? Hex(static_cast<uint32_t>(address)) : wxString("--------"));
		std::string text(16, '?');
		for (int col = 0; col < 16; ++col)
		{
			const size_t i = static_cast<size_t>(row) * 16 + col;
			if (m_valid[i]) text[col] = m_bytes[i] >= 32 && m_bytes[i] < 127 ? static_cast<char>(m_bytes[i]) : '.';
		}
		SetCell(m_hex, row, 16, Text(text));
	}
	m_hex->EndBatch();
}

// Status bar: the selected byte read as each scalar type.
void MemoryEngineWindow::ShowByteValues(uint32_t address)
{
	wxString status = "0x" + Hex(address);
	for (const char* type : {"u8", "s8", "u16", "s16", "u32", "s32", "f32"})
	{
		std::vector<uint8_t> bytes(MemoryEngineValue::Size(type));
		std::string error;
		if (uint64_t{address} + bytes.size() - 1 > UINT32_MAX || !GuestMemory::Read(address, bytes.data(), bytes.size(), error)) break;
		status += wxString::Format("   %s %s", type, Text(MemoryEngineValue::Decode(type, bytes)));
	}
	SetStatusText(status);
}

bool MemoryEngineWindow::Resolve(const std::string& expression, uint32_t& address, std::string& error) const
{
	try
	{
		std::vector<MemoryEngineValue::ChainStep> steps;
		return MemoryEngineValue::WalkChain(MemoryEngineValue::ParseExpression(expression), Read32, steps, address, error);
	}
	catch (const std::exception& e) { error = e.what(); return false; }
}

bool MemoryEngineWindow::ReadValue(const std::string& expression, const std::string& type, uint32_t& address, std::string& value, bool hex) const
{
	try
	{
		if (!Resolve(expression, address, value)) return false;
		std::vector<uint8_t> bytes(MemoryEngineValue::Size(type));
		if (!GuestMemory::Read(address, bytes.data(), bytes.size(), value)) return false;
		value = FormatValue(type, bytes, hex);
		return true;
	}
	catch (const std::exception& e) { value = e.what(); return false; }
}

// ---- Watches --------------------------------------------------------------------------------

void MemoryEngineWindow::BuildWatches(wxPanel* panel)
{
	auto* layout = new wxBoxSizer(wxVERTICAL);
	auto* actions = new wxBoxSizer(wxHORIZONTAL);
	Button(panel, actions, _("Import..."), [this] { ImportWatches(); },
		_("Import CemuMemoryEngine JSON (including TWWHD.json) or this window's export. Preset addresses depend on the exact game build; imports never write memory."));
	Button(panel, actions, _("Export..."), [this] { ExportWatches(); });
	Button(panel, actions, _("Remove"), [this] {
		const auto selected = SelectedWatches();
		for (auto it = selected.rbegin(); it != selected.rend(); ++it) m_watches.erase(m_watches.begin() + *it);
		if (!selected.empty()) WatchesChanged();
	}, _("Remove the selected watches"));
	Button(panel, actions, _("Write saved"), [this] {
		const auto selected = SelectedWatches();
		if (selected.empty()) ShowError("Select a watch first");
		else WriteSaved(selected, false);
	}, _("Write each selected watch's saved value to memory"));
	Button(panel, actions, _("Freeze"), [this] {
		const auto selected = SelectedWatches();
		if (selected.empty()) { ShowError("Select a watch first"); return; }
		const bool freeze = !m_watches[selected[0]].frozen;
		for (const long index : selected) m_watches[index].frozen = freeze;
		WatchesChanged();
	}, _("Toggle writing the saved value continuously (every 100 ms) for the selected watches"));
	m_watchHex = new wxCheckBox(panel, wxID_ANY, _("Hex display"));
	m_watchHex->SetToolTip(_("Show integer values in hexadecimal"));
	m_watchHex->Bind(wxEVT_CHECKBOX, [this](wxCommandEvent&) { RefreshWatches(); m_watchList->Refresh(); });
	actions->Add(m_watchHex, 0, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, 6);
	layout->Add(actions, 0, wxEXPAND | wxALL, 2);
	auto* list = new VirtualList(panel, true);
	m_watchList = list;
	list->InsertColumn(0, _("Description"), wxLIST_FORMAT_LEFT, 180);
	list->InsertColumn(1, _("Address / chain"), wxLIST_FORMAT_LEFT, 150);
	list->InsertColumn(2, _("Points to"), wxLIST_FORMAT_LEFT, 74);
	list->InsertColumn(3, _("Type"), wxLIST_FORMAT_LEFT, 46);
	list->InsertColumn(4, _("Live value"), wxLIST_FORMAT_LEFT, 160);
	list->InsertColumn(5, _("Saved"), wxLIST_FORMAT_LEFT, 90);
	list->InsertColumn(6, _("Frozen"), wxLIST_FORMAT_LEFT, 50);
	list->text = [this](long item, long column) -> wxString {
		if (item < 0 || static_cast<size_t>(item) >= m_watches.size()) return {};
		const auto& watch = m_watches[item];
		switch (column)
		{
		case 0: return Text(watch.label);
		case 1: return Text(watch.expression);
		case 2: return watch.valid ? Text(watch.resolved) : wxString("--");
		case 3: return Text(watch.type);
		case 4: return Text(watch.live);
		case 5: return Text(watch.saved);
		default: return watch.frozen ? _("frozen") : wxString();
		}
	};
	list->attr = [this](long item) -> wxItemAttr* {
		return item >= 0 && static_cast<size_t>(item) < m_watches.size() ? FlashAttr(m_watches[item].flash) : nullptr;
	};
	list->Bind(wxEVT_LIST_ITEM_SELECTED, [this](wxListEvent& event) { SelectWatch(event.GetIndex()); });
	list->Bind(wxEVT_LIST_ITEM_ACTIVATED, [this](wxListEvent& event) { EditLiveValue(event.GetIndex()); });
	list->Bind(wxEVT_LIST_ITEM_RIGHT_CLICK, [this](wxListEvent& event) { WatchMenu(event.GetIndex()); });
	list->Bind(wxEVT_KEY_DOWN, [this](wxKeyEvent& event) {
		if (event.GetKeyCode() != WXK_DELETE && event.GetKeyCode() != WXK_BACK) { event.Skip(); return; }
		const auto selected = SelectedWatches();
		for (auto it = selected.rbegin(); it != selected.rend(); ++it) m_watches.erase(m_watches.begin() + *it);
		if (!selected.empty()) WatchesChanged();
	});
	layout->Add(list, 1, wxEXPAND | wxLEFT | wxRIGHT, 2);
	auto* edit = new wxBoxSizer(wxHORIZONTAL);
	m_watchLabel = Field(panel, edit, "", 120, 2);
	m_watchLabel->SetHint(_("Description"));
	m_watchExpression = Field(panel, edit, "10000000", 110, 2);
	m_watchExpression->SetHint(_("Address or base,offset,offset"));
	m_watchExpression->SetToolTip(_("Hex address, or a pointer chain: base,offset,offset... (each comma reads a big-endian u32, then adds a signed hex offset)"));
	Button(panel, edit, _("Levels..."), [this] { EditChain(-1); }, _("Edit the address as a multi-level pointer: base address plus one offset per level, with every level's read shown live"));
	m_watchType = TypeChoice(panel);
	edit->Add(m_watchType, 0, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	m_watchSaved = Field(panel, edit, "", 80, 1);
	m_watchSaved->SetHint(_("Saved value"));
	auto store = [this](bool update) {
		if (!update && m_watches.size() >= MaxWatches) { ShowError("Watch limit is 1000"); return; }
		Watch watch{m_watchLabel->GetValue().utf8_string(), MemoryEngineValue::Trim(m_watchExpression->GetValue().utf8_string()),
			m_watchType->GetStringSelection().utf8_string(), m_watchSaved->GetValue().utf8_string(), false, {}, {}, false, {}};
		// Validate the expression's syntax without requiring the title or pointer target to be active.
		try { MemoryEngineValue::ParseExpression(watch.expression); }
		catch (const std::exception& e) { ShowError(e.what()); return; }
		if (update)
		{
			const auto selected = SelectedWatches();
			if (selected.size() != 1) { ShowError("Select one watch to update"); return; }
			watch.frozen = m_watches[selected[0]].frozen;
			m_watches[selected[0]] = std::move(watch);
		}
		else m_watches.push_back(std::move(watch));
		WatchesChanged();
	};
	Button(panel, edit, _("Add"), [store] { store(false); });
	Button(panel, edit, _("Update"), [store] { store(true); }, _("Save these fields into the selected watch"));
	layout->Add(edit, 0, wxEXPAND | wxALL, 2);
	panel->SetSizer(layout);
}

std::vector<long> MemoryEngineWindow::SelectedWatches() const
{
	std::vector<long> result;
	for (long item = m_watchList->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED); item >= 0;
		 item = m_watchList->GetNextItem(item, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED))
		if (static_cast<size_t>(item) < m_watches.size()) result.push_back(item);
	return result;
}

void MemoryEngineWindow::SelectWatch(long index)
{
	if (index < 0 || static_cast<size_t>(index) >= m_watches.size()) return;
	const auto& watch = m_watches[index];
	m_watchLabel->ChangeValue(Text(watch.label));
	m_watchExpression->ChangeValue(Text(watch.expression));
	m_watchType->SetStringSelection(Text(watch.type));
	m_watchSaved->ChangeValue(Text(watch.saved));
}

void MemoryEngineWindow::WatchMenu(long index)
{
	if (index < 0 || static_cast<size_t>(index) >= m_watches.size()) return;
	if (m_watchList->GetItemState(index, wxLIST_STATE_SELECTED) == 0)
	{
		for (const long item : SelectedWatches()) m_watchList->SetItemState(item, 0, wxLIST_STATE_SELECTED);
		m_watchList->SetItemState(index, wxLIST_STATE_SELECTED | wxLIST_STATE_FOCUSED, wxLIST_STATE_SELECTED | wxLIST_STATE_FOCUSED);
	}
	wxMenu menu;
	auto add = [&menu, this](const wxString& label, std::function<void()> action, bool checked = false, bool check = false) {
		auto* item = check ? menu.AppendCheckItem(wxID_ANY, label) : menu.Append(wxID_ANY, label);
		if (check) item->Check(checked);
		menu.Bind(wxEVT_MENU, [action = std::move(action)](wxCommandEvent&) { action(); }, item->GetId());
	};
	const auto& watch = m_watches[index];
	add(_("Edit live value..."), [this, index] { EditLiveValue(index); });
	add(_("Pointer levels..."), [this, index] { EditChain(index); });
	add(_("View in hex"), [this, index] {
		uint32_t address;
		std::string error;
		if (!Resolve(m_watches[index].expression, address, error)) ShowError(error);
		else { Navigate(address); m_notebook->SetSelection(0); }
	});
	menu.AppendSeparator();
	add(_("Freeze (write saved value continuously)"), [this, index] {
		const bool freeze = !m_watches[index].frozen;
		for (const long item : SelectedWatches()) m_watches[item].frozen = freeze;
		WatchesChanged();
	}, watch.frozen, true);
	add(_("Write saved value"), [this] { WriteSaved(SelectedWatches(), false); });
	add(_("Save live value"), [this] {
		for (const long item : SelectedWatches())
			if (m_watches[item].valid) m_watches[item].saved = m_watches[item].live;
		WatchesChanged();
	});
	menu.AppendSeparator();
	add(_("Copy address / chain"), [this, index] { CopyText(Text(m_watches[index].expression)); });
	add(_("Copy resolved address"), [this, index] {
		uint32_t address;
		std::string error;
		if (Resolve(m_watches[index].expression, address, error)) CopyText(Hex(address));
		else ShowError(error);
	});
	add(_("Copy live value"), [this, index] { CopyText(Text(m_watches[index].live)); });
	menu.AppendSeparator();
	add(_("Remove"), [this] {
		const auto selected = SelectedWatches();
		for (auto it = selected.rbegin(); it != selected.rend(); ++it) m_watches.erase(m_watches.begin() + *it);
		if (!selected.empty()) WatchesChanged();
	});
	PopupMenu(&menu);
}

void MemoryEngineWindow::EditLiveValue(long index)
{
	if (index < 0 || static_cast<size_t>(index) >= m_watches.size()) return;
	const Watch watch = m_watches[index];
	wxTextEntryDialog dialog(this, Text(watch.label.empty() ? watch.expression : watch.label) + "  (" + Text(watch.type) + ")",
		_("Write live value"), watch.valid ? Text(watch.live) : wxString());
	if (dialog.ShowModal() != wxID_OK) return;
	try
	{
		uint32_t address;
		std::string error;
		if (!Resolve(watch.expression, address, error)) throw std::runtime_error(error);
		const auto bytes = MemoryEngineValue::Encode(watch.type, dialog.GetValue().utf8_string());
		if (!GuestMemory::Write(address, bytes.data(), bytes.size(), error)) throw std::runtime_error(error);
		SetStatusText(_("Wrote ") + dialog.GetValue() + _(" at ") + Hex(address));
		RefreshWatches();
	}
	catch (const std::exception& e) { ShowError(e.what()); }
}

void MemoryEngineWindow::EditChain(long index)
{
	const bool editing = index >= 0 && static_cast<size_t>(index) < m_watches.size();
	const std::string expression = editing ? m_watches[index].expression : MemoryEngineValue::Trim(m_watchExpression->GetValue().utf8_string());
	const std::string type = editing ? m_watches[index].type : m_watchType->GetStringSelection().utf8_string();
	ChainDialog dialog(this, expression, type, m_watchHex->GetValue());
	if (dialog.ShowModal() != wxID_OK) return;
	if (editing)
	{
		m_watches[index].expression = dialog.Expression();
		WatchesChanged();
		SelectWatch(index);
	}
	else m_watchExpression->ChangeValue(Text(dialog.Expression()));
}

void MemoryEngineWindow::WriteSaved(const std::vector<long>& indices, bool quiet)
{
	for (const long index : indices)
	{
		if (index < 0 || static_cast<size_t>(index) >= m_watches.size()) continue;
		const auto& watch = m_watches[index];
		try
		{
			uint32_t address;
			std::string error;
			if (!Resolve(watch.expression, address, error)) throw std::runtime_error(error);
			const auto bytes = MemoryEngineValue::Encode(watch.type, watch.saved);
			if (!GuestMemory::Write(address, bytes.data(), bytes.size(), error)) throw std::runtime_error(error);
			if (!quiet) SetStatusText(_("Wrote saved value at ") + Hex(address));
		}
		catch (const std::exception& e)
		{
			if (quiet) SetStatusText(Text(watch.label + ": " + e.what()));
			else { ShowError(watch.label + ": " + e.what()); return; }
		}
	}
	if (!quiet) RefreshWatches();
}

void MemoryEngineWindow::WatchesChanged(bool save)
{
	m_watchList->SetItemCount(static_cast<long>(m_watches.size()));
	RefreshWatches();
	m_watchList->Refresh();
	if (save) SaveWatchFile();
}

// Reads only the watches on screen; a row is redrawn only when its value or flash changed.
void MemoryEngineWindow::RefreshWatches(bool read)
{
	if (m_watchList->GetItemCount() != static_cast<long>(m_watches.size()))
		m_watchList->SetItemCount(static_cast<long>(m_watches.size()));
	if (m_watches.empty()) return;
	const bool hex = m_watchHex->GetValue();
	const long top = std::max(0L, m_watchList->GetTopItem());
	const long end = std::min(static_cast<long>(m_watches.size()), top + m_watchList->GetCountPerPage() + 2);
	for (long index = top; index < end; ++index)
	{
		auto& watch = m_watches[index];
		const std::string before = watch.live;
		const bool wasValid = watch.valid;
		const int8_t level = watch.flash.level;
		FlashKind change = FlashKind::Same;
		if (read)
		{
			uint32_t address{};
			std::string value;
			watch.valid = ReadValue(watch.expression, watch.type, address, value, hex);
			watch.resolved = watch.valid ? Hex(address).utf8_string() : "";
			watch.live = std::move(value);
			if (wasValid && watch.valid) change = MemoryEngineValue::ValueChange(before, watch.live);
		}
		MemoryEngineValue::Step(watch.flash, change, FlashSteps);
		if (watch.live != before || watch.valid != wasValid || watch.flash.level != level) m_watchList->RefreshItem(index);
	}
}

std::vector<MemoryEngineWindow::Watch> MemoryEngineWindow::ParseWatches(const std::string& json) const
{
	rapidjson::Document document;
	document.Parse(json.data(), json.size());
	if (document.HasParseError()) throw std::invalid_argument("Invalid JSON file");
	std::vector<Watch> imported;
	auto stringField = [](const rapidjson::Value& value, const char* field) -> std::string {
		if (!value.HasMember(field) || !value[field].IsString()) throw std::invalid_argument(std::string("Missing text field: ") + field);
		return value[field].GetString();
	};
	if (document.IsObject() && document.HasMember("watches") && document["watches"].IsArray())
	{
		for (const auto& entry : document["watches"].GetArray())
		{
			if (!entry.IsObject()) throw std::invalid_argument("Watch entry must be an object");
			Watch watch{stringField(entry, "label"), stringField(entry, "expression"), stringField(entry, "type"), stringField(entry, "saved"), false, {}, {}, false, {}};
			watch.frozen = entry.HasMember("frozen") && entry["frozen"].IsBool() && entry["frozen"].GetBool();
			MemoryEngineValue::Size(watch.type);
			MemoryEngineValue::ParseExpression(watch.expression);
			imported.push_back(std::move(watch));
			if (imported.size() > MaxWatches) throw std::invalid_argument("Watch limit is 1000");
		}
	}
	else if (document.IsArray())
	{
		std::function<void(const rapidjson::Value&, const std::string&, unsigned)> load;
		load = [&](const rapidjson::Value& entries, const std::string& folder, unsigned depth) {
			if (depth > 16) throw std::invalid_argument("Folder nesting exceeds 16 levels");
			for (const auto& entry : entries.GetArray())
			{
				if (!entry.IsObject()) throw std::invalid_argument("Watch entry must be an object");
				if (entry.HasMember("type") && entry["type"].IsString() && std::string(entry["type"].GetString()) == "folder")
				{
					if (!entry.HasMember("children") || !entry["children"].IsArray()) throw std::invalid_argument("Folder children must be an array");
					load(entry["children"], folder + stringField(entry, "name") + " / ", depth + 1);
					continue;
				}
				if (!entry.HasMember("offset") || !entry["offset"].IsUint() || !entry["offset"].GetUint()) throw std::invalid_argument("Watch offset must be a nonzero 32-bit guest address");
				Watch watch;
				watch.label = folder + stringField(entry, "description");
				watch.expression = Hex(entry["offset"].GetUint()).utf8_string();
				std::string type = stringField(entry, "dtype");
				if (type == "pointer")
				{
					type = stringField(entry, "ptr_sub_type");
					if (type == "pointer") throw std::invalid_argument("Recursive pointer subtype is ambiguous; use Pointer levels to enter the chain");
					if (!entry.HasMember("ptr_extra_offset") || !entry["ptr_extra_offset"].IsInt64()) throw std::invalid_argument("Pointer offset must be an integer");
					const int64_t offset = entry["ptr_extra_offset"].GetInt64();
					if (offset < -static_cast<int64_t>(UINT32_MAX) || offset > UINT32_MAX) throw std::invalid_argument("Pointer offset exceeds 32 bits");
					watch.expression += "," + std::string(offset < 0 ? "-" : "") + Hex(static_cast<uint32_t>(offset < 0 ? -offset : offset)).utf8_string();
				}
				watch.type = ImportedType(type);
				if (entry.HasMember("saved_value"))
				{
					const auto& saved = entry["saved_value"];
					if (saved.IsString()) watch.saved = saved.GetString();
					else
					{
						rapidjson::StringBuffer buffer;
						rapidjson::Writer<rapidjson::StringBuffer> writer(buffer);
						saved.Accept(writer);
						watch.saved = buffer.GetString();
					}
				}
				imported.push_back(std::move(watch));
				if (imported.size() > MaxWatches) throw std::invalid_argument("Watch limit is 1000");
			}
		};
		load(document, "", 0);
	}
	else throw std::invalid_argument("Expected a CemuMemoryEngine array or a native watches object");
	for (const auto& watch : imported)
		if (watch.expression.size() > 512 || watch.label.size() > 1024 || watch.saved.size() > 2048) throw std::invalid_argument("Watch field is too long");
	return imported;
}

std::string MemoryEngineWindow::WatchesJson() const
{
	rapidjson::StringBuffer buffer;
	rapidjson::PrettyWriter<rapidjson::StringBuffer> writer(buffer);
	writer.StartObject();
	writer.Key("version"); writer.Int(1);
	writer.Key("watches"); writer.StartArray();
	for (const auto& watch : m_watches)
	{
		writer.StartObject();
		writer.Key("label"); writer.String(watch.label.c_str());
		writer.Key("expression"); writer.String(watch.expression.c_str());
		writer.Key("type"); writer.String(watch.type.c_str());
		writer.Key("saved"); writer.String(watch.saved.c_str());
		if (watch.frozen) { writer.Key("frozen"); writer.Bool(true); }
		writer.EndObject();
	}
	writer.EndArray(); writer.EndObject();
	return std::string(buffer.GetString(), buffer.GetSize());
}

void MemoryEngineWindow::ImportWatches()
{
	wxFileDialog dialog(this, _("Import CemuMemoryEngine or native watches"), "", "", "JSON files (*.json)|*.json", wxFD_OPEN | wxFD_FILE_MUST_EXIST);
	if (dialog.ShowModal() != wxID_OK) return;
	try
	{
		const std::filesystem::path path(dialog.GetPath().utf8_string());
		if (std::filesystem::file_size(path) > 2 * 1024 * 1024) throw std::invalid_argument("Watch files must be smaller than 2 MiB");
		std::ifstream file(path, std::ios::binary);
		if (!file) throw std::runtime_error("Could not open watch file");
		const std::string json((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
		auto imported = ParseWatches(json);
		for (auto& watch : imported) watch.frozen = false;              // an import never writes memory
		if (imported.size() + m_watches.size() > MaxWatches) throw std::invalid_argument("Import would exceed the 1000-watch limit");
		const auto count = imported.size();
		m_watches.insert(m_watches.end(), std::make_move_iterator(imported.begin()), std::make_move_iterator(imported.end()));
		WatchesChanged();
		SetStatusText(wxString::Format("Imported %llu watches; no memory was written. Verify game-build addresses before editing.",
			static_cast<unsigned long long>(count)));
	}
	catch (const std::exception& e) { ShowError(e.what()); }
}

void MemoryEngineWindow::ExportWatches()
{
	wxFileDialog dialog(this, _("Export watches"), "", "cemu-watches.json", "JSON files (*.json)|*.json", wxFD_SAVE | wxFD_OVERWRITE_PROMPT);
	if (dialog.ShowModal() != wxID_OK) return;
	try
	{
		const std::string json = WatchesJson();
		std::ofstream file(std::filesystem::path(dialog.GetPath().utf8_string()), std::ios::binary);
		file.write(json.data(), static_cast<std::streamsize>(json.size()));
		if (!file) throw std::runtime_error("Could not write watch file");
		SetStatusText(_("Exported watches."));
	}
	catch (const std::exception& e) { ShowError(e.what()); }
}

// The watch list is kept between sessions in the user data folder (memory_engine_watches.json).
// Frozen watches come back unfrozen: nothing is written to a game until you ask again.
void MemoryEngineWindow::LoadWatchFile()
{
	try
	{
		const auto path = ActiveSettings::GetUserDataPath("memory_engine_watches.json");
		if (!std::filesystem::exists(path) || std::filesystem::file_size(path) > 2 * 1024 * 1024) return;
		std::ifstream file(path, std::ios::binary);
		const std::string json((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
		m_watches = ParseWatches(json);
		for (auto& watch : m_watches) watch.frozen = false;
		WatchesChanged(false);
	}
	catch (const std::exception& e) { SetStatusText(_("Saved watch list not loaded: ") + Text(e.what())); }
}

void MemoryEngineWindow::SaveWatchFile()
{
	try
	{
		const auto path = ActiveSettings::GetUserDataPath("memory_engine_watches.json");
		const auto temporary = std::filesystem::path(path).concat(".tmp");
		const std::string json = WatchesJson();
		{
			std::ofstream file(temporary, std::ios::binary | std::ios::trunc);
			file.write(json.data(), static_cast<std::streamsize>(json.size()));
			if (!file) throw std::runtime_error("could not write");
		}
		std::filesystem::rename(temporary, path);
	}
	catch (const std::exception& e) { SetStatusText(_("Watch list not saved: ") + Text(e.what())); }
}

// ---- Find -----------------------------------------------------------------------------------

void MemoryEngineWindow::BuildSearch(wxPanel* panel)
{
	auto* layout = new wxBoxSizer(wxVERTICAL);
	auto* query = new wxBoxSizer(wxHORIZONTAL);
	m_searchType = TypeChoice(panel);
	m_searchType->SetToolTip(_("Value type (fixed until Clear once results exist)"));
	query->Add(m_searchType, 0, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	m_scanKind = new wxChoice(panel, wxID_ANY);
	query->Add(m_scanKind, 0, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	m_searchValue = Field(panel, query, "", 110, 1, wxTE_PROCESS_ENTER);
	m_searchValue->SetHint(_("Value"));
	m_searchValue2 = Field(panel, query, "", 90, 1, wxTE_PROCESS_ENTER);
	m_searchValue2->SetHint(_("and"));
	m_searchHex = new wxCheckBox(panel, wxID_ANY, _("Hex"));
	m_searchHex->SetToolTip(_("Integers typed and shown in hexadecimal"));
	query->Add(m_searchHex, 0, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, 4);
	Label(panel, query, _("Align"));
	m_align = new wxChoice(panel, wxID_ANY, wxDefaultPosition, wxDefaultSize, std::size(Alignments), Alignments);
	m_align->SetSelection(2);
	m_align->SetToolTip(_("Only addresses that are a multiple of this are checked"));
	query->Add(m_align, 0, wxALIGN_CENTER_VERTICAL | wxALL, 1);
	layout->Add(query, 0, wxEXPAND | wxALL, 2);

	auto* range = new wxBoxSizer(wxHORIZONTAL);
	Label(panel, range, _("From"));
	m_searchStart = Field(panel, range, "10000000", 80);
	Label(panel, range, _("to"));
	m_searchEnd = Field(panel, range, "50000000", 80);
	m_searchEnd->SetToolTip(_("Exclusive end (hex). Unmapped parts of the range are skipped."));
	m_firstScan = Button(panel, range, _("First scan"), [this] { FirstScan(); }, _("Start a new search over the range"));
	m_nextScan = Button(panel, range, _("Next scan"), [this] { NextScan(); }, _("Keep only the results that pass this scan"));
	m_cancel = Button(panel, range, _("Cancel"), [this] { FinishScan(_("Scan cancelled"), true); });
	Button(panel, range, _("Clear"), [this] { ClearScan(); }, _("Forget the results and start over"));
	m_progress = new wxGauge(panel, wxID_ANY, 1000, wxDefaultPosition, wxSize(90, 8));
	range->Add(m_progress, 0, wxALIGN_CENTER_VERTICAL | wxALL, 3);
	m_scanSummary = new wxStaticText(panel, wxID_ANY, _("No results"));
	range->Add(m_scanSummary, 1, wxALIGN_CENTER_VERTICAL | wxLEFT, 6);
	layout->Add(range, 0, wxEXPAND | wxALL, 2);

	auto* list = new VirtualList(panel, true);
	m_results = list;
	list->InsertColumn(0, _("Address"), wxLIST_FORMAT_LEFT, 90);
	list->InsertColumn(1, _("Value"), wxLIST_FORMAT_LEFT, 220);
	list->InsertColumn(2, _("Previous"), wxLIST_FORMAT_LEFT, 220);
	list->InsertColumn(3, _("Region"), wxLIST_FORMAT_LEFT, 120);
	list->text = [this](long item, long column) -> wxString {
		uint32_t address{};
		const uint8_t* previous{};
		if (item < 0 || !Result(static_cast<size_t>(item), address, previous)) return {};
		const bool hex = m_searchHex->GetValue();
		try
		{
			switch (column)
			{
			case 0: return Hex(address);
			case 1:
			{
				std::vector<uint8_t> bytes;
				return ReadDisplay(address, m_resultType, m_width, bytes) ? Text(FormatValue(m_resultType, bytes, hex)) : wxString("??");
			}
			case 2: return Text(FormatValue(m_resultType, std::vector<uint8_t>(previous, previous + m_width), hex));
			default: return RegionName(address);
			}
		}
		catch (const std::exception&) { return "??"; }
	};
	list->Bind(wxEVT_LIST_ITEM_ACTIVATED, [this](wxListEvent& event) {
		uint32_t address{};
		const uint8_t* previous{};
		if (Result(static_cast<size_t>(event.GetIndex()), address, previous)) { Navigate(address); m_notebook->SetSelection(0); }
	});
	list->Bind(wxEVT_LIST_ITEM_RIGHT_CLICK, [this](wxListEvent& event) {
		uint32_t address{};
		const uint8_t* previous{};
		if (!Result(static_cast<size_t>(event.GetIndex()), address, previous)) return;
		wxMenu menu;
		const int add = wxWindow::NewControlId(), view = wxWindow::NewControlId(), copy = wxWindow::NewControlId();
		menu.Append(add, _("Add selected to watches"));
		menu.Append(view, _("View in hex"));
		menu.Append(copy, _("Copy address"));
		menu.Bind(wxEVT_MENU, [this](wxCommandEvent&) { AddResults(false); }, add);
		menu.Bind(wxEVT_MENU, [this, address](wxCommandEvent&) { Navigate(address); m_notebook->SetSelection(0); }, view);
		menu.Bind(wxEVT_MENU, [this, address](wxCommandEvent&) { CopyText(Hex(address)); }, copy);
		PopupMenu(&menu);
	});
	layout->Add(list, 1, wxEXPAND | wxLEFT | wxRIGHT, 2);
	auto* bottom = new wxBoxSizer(wxHORIZONTAL);
	Button(panel, bottom, _("Add selected to watches"), [this] { AddResults(false); });
	Button(panel, bottom, _("Add all listed"), [this] { AddResults(true); }, _("Add every listed result (up to the 1000-watch limit)"));
	layout->Add(bottom, 0, wxEXPAND | wxALL, 2);
	panel->SetSizer(layout);

	m_searchType->Bind(wxEVT_CHOICE, [this](wxCommandEvent&) {
		const auto type = m_searchType->GetStringSelection().utf8_string();
		const size_t size = MemoryEngineValue::IsNumeric(type) ? MemoryEngineValue::Size(type) : 1;
		m_align->SetSelection(size >= 4 ? 2 : size == 2 ? 1 : 0);
		ScanTypeChanged();
	});
	m_scanKind->Bind(wxEVT_CHOICE, [this](wxCommandEvent&) { ScanTypeChanged(); });
	auto enter = [this](wxCommandEvent&) { if (m_hasResults) NextScan(); else FirstScan(); };
	m_searchValue->Bind(wxEVT_TEXT_ENTER, enter);
	m_searchValue2->Bind(wxEVT_TEXT_ENTER, enter);
	m_searchHex->Bind(wxEVT_CHECKBOX, [this](wxCommandEvent&) { m_results->Refresh(); });
	ScanTypeChanged();
}

// Offers the scan types that fit: first or next scan, numbers or text; shows the second value field
// only for "Value between" and locks the type and alignment while results exist.
void MemoryEngineWindow::ScanTypeChanged()
{
	const std::string type = m_hasResults ? m_resultType : m_searchType->GetStringSelection().utf8_string();
	const bool numeric = MemoryEngineValue::IsNumeric(type);
	const wxString current = m_scanKind->GetStringSelection();
	wxArrayString labels;
	for (const auto& info : MemoryEngineValue::ScanTypes())
		if ((m_hasResults ? info.next : info.first) && (numeric || info.text)) labels.Add(info.label);
	if (m_scanKind->GetStrings() != labels)
	{
		m_scanKind->Set(labels);
		if (!m_scanKind->SetStringSelection(current)) m_scanKind->SetSelection(0);
	}
	const wxString selected = m_scanKind->GetStringSelection();
	bool values = true, between = false;
	for (const auto& info : MemoryEngineValue::ScanTypes())
		if (selected == info.label) { values = info.values; between = info.scan == Scan::Between; }
	m_searchValue->Enable(values);
	m_searchValue2->Show(between);
	m_searchType->Enable(!m_hasResults && m_phase == ScanPhase::Idle);
	m_align->Enable(!m_hasResults && m_phase == ScanPhase::Idle);
	m_searchStart->Enable(!m_hasResults && m_phase == ScanPhase::Idle);
	m_searchEnd->Enable(!m_hasResults && m_phase == ScanPhase::Idle);
	m_firstScan->Enable(m_phase == ScanPhase::Idle);
	m_nextScan->Enable(m_hasResults && m_phase == ScanPhase::Idle);
	m_cancel->Enable(m_phase != ScanPhase::Idle);
	m_scanKind->GetParent()->Layout();
}

void MemoryEngineWindow::StartScan(ScanPhase phase, const wxString& status)
{
	m_phase = phase;
	m_workDone = 0;
	m_progress->SetValue(0);
	SetStatusText(status);
	ScanTypeChanged();
	m_searchTimer.Start(5);
}

void MemoryEngineWindow::FirstScan()
{
	if (m_phase != ScanPhase::Idle) return;
	try
	{
		const std::string type = m_searchType->GetStringSelection().utf8_string();
		const Scan scan = [this] {
			for (const auto& info : MemoryEngineValue::ScanTypes()) if (m_scanKind->GetStringSelection() == info.label) return info.scan;
			return Scan::Exact;
		}();
		auto criteria = MemoryEngineValue::MakeCriteria(type, scan, m_searchValue->GetValue().utf8_string(),
			m_searchValue2->GetValue().utf8_string(), m_searchHex->GetValue(), true);
		const uint64_t start = MemoryEngineValue::Address(m_searchStart->GetValue().utf8_string());
		const uint64_t end = MemoryEngineValue::Unsigned(m_searchEnd->GetValue().utf8_string(), 16);
		if (end > uint64_t{UINT32_MAX} + 1 || end <= start) throw std::invalid_argument("The range must end after it starts, within 32-bit guest memory");
		std::vector<Segment> segments;
		uint64_t total = 0;
		for (const auto& region : GuestMemory::GetRegions())
		{
			const uint64_t from = std::max<uint64_t>(start, region.address), to = std::min<uint64_t>(end, uint64_t{region.address} + region.size);
			if (from < to) { segments.push_back({static_cast<uint32_t>(from), to - from}); total += to - from; }
		}
		std::sort(segments.begin(), segments.end(), [](const Segment& a, const Segment& b) { return a.address < b.address; });
		if (segments.empty()) throw std::invalid_argument("No mapped guest memory in that range (is a game running?)");
		if (scan == Scan::Unknown && total > MaxSnapshotBytes)
			throw std::invalid_argument(wxString::Format("An unknown-initial-value scan copies the whole range: %llu MiB is mapped there, the limit is %llu MiB. Narrow From / to.",
				static_cast<unsigned long long>(total >> 20), static_cast<unsigned long long>(MaxSnapshotBytes >> 20)).utf8_string());
		ClearScan();
		m_criteria = std::move(criteria);
		m_resultType = type;
		m_width = m_criteria.width;
		m_resultAlign = static_cast<uint32_t>(std::stoul(m_align->GetStringSelection().utf8_string()));
		m_segments = std::move(segments);
		m_segmentIndex = 0;
		m_segmentOffset = 0;
		m_workTotal = total;
		m_overflow = false;
		StartScan(scan == Scan::Unknown ? ScanPhase::FirstSnapshot : ScanPhase::First,
			scan == Scan::Unknown ? _("Copying memory for an unknown-initial-value scan...") : _("Scanning..."));
	}
	catch (const std::exception& e) { ShowError(e.what()); }
}

void MemoryEngineWindow::NextScan()
{
	if (m_phase != ScanPhase::Idle || !m_hasResults) return;
	try
	{
		const Scan scan = [this] {
			for (const auto& info : MemoryEngineValue::ScanTypes()) if (m_scanKind->GetStringSelection() == info.label) return info.scan;
			return Scan::Exact;
		}();
		m_criteria = MemoryEngineValue::MakeCriteria(m_resultType, scan, m_searchValue->GetValue().utf8_string(),
			m_searchValue2->GetValue().utf8_string(), m_searchHex->GetValue(), false, m_width);
		m_cursor = 0;
		m_newMatches.clear();
		m_newPrevious.clear();
		m_newBlocks.clear();
		m_overflow = false;
		const bool blocks = !m_blocks.empty();
		m_workTotal = blocks ? m_blocks.size() : m_matches.size();
		StartScan(blocks ? ScanPhase::NextBlocks : ScanPhase::Next, _("Next scan..."));
	}
	catch (const std::exception& e) { ShowError(e.what()); }
}

void MemoryEngineWindow::ClearScan()
{
	if (m_phase != ScanPhase::Idle) FinishScan(_("Scan cancelled"), true);
	m_hasResults = false;
	m_matches.clear(); m_matches.shrink_to_fit();
	m_previous.clear(); m_previous.shrink_to_fit();
	m_blocks.clear(); m_blocks.shrink_to_fit();
	m_display.clear();
	m_blockTotal = 0;
	m_results->SetItemCount(0);
	m_results->Refresh();
	m_progress->SetValue(0);
	m_scanSummary->SetLabel(_("No results"));
	ScanTypeChanged();
}

// Appends one result: its address and `m_width` bytes of its value (zero-padded past `available`).
void MemoryEngineWindow::Store(std::vector<uint32_t>& addresses, std::vector<uint8_t>& previous, uint32_t address, const uint8_t* bytes, size_t available)
{
	addresses.push_back(address);
	const size_t copied = std::min(available, m_width);
	previous.insert(previous.end(), bytes, bytes + copied);
	previous.insert(previous.end(), m_width - copied, 0);
}

// Does a slice of the current scan per timer tick (about 25 ms of work), so the window stays responsive.
void MemoryEngineWindow::ScanStep()
{
	if (m_phase == ScanPhase::Idle) return;
	const auto started = std::chrono::steady_clock::now();
	const auto& c = m_criteria;
	const uint32_t align = m_resultAlign;
	// Bytes past a chunk that a value starting inside it may need (wildcard strings: up to 255).
	const size_t tail = c.glob.empty() ? m_width - 1 : 255;
	while (std::chrono::steady_clock::now() - started < ScanTickBudget)
	{
		if (m_phase == ScanPhase::First || m_phase == ScanPhase::FirstSnapshot)
		{
			if (m_segmentIndex >= m_segments.size()) { FinishScan(_("First scan complete")); return; }
			const Segment& segment = m_segments[m_segmentIndex];
			const uint64_t remaining = segment.size - m_segmentOffset;
			const uint64_t own = std::min(remaining, m_phase == ScanPhase::First ? FirstScanChunk : SnapshotBlock);
			const uint64_t extra = std::min<uint64_t>(tail, remaining - own);
			const uint32_t base = static_cast<uint32_t>(segment.address + m_segmentOffset);
			std::vector<uint8_t> bytes(static_cast<size_t>(own + extra));
			std::string error;
			if (!GuestMemory::Read(base, bytes.data(), bytes.size(), error)) { FinishScan(_("Scan stopped: ") + Text(error), true); return; }
			const size_t first = (align - base % align) % align;
			if (m_phase == ScanPhase::First)
			{
				auto consider = [&](size_t offset) {
					if (MemoryEngineValue::Test(c, bytes.data() + offset, bytes.size() - offset, nullptr))
						Store(m_matches, m_previous, base + static_cast<uint32_t>(offset), bytes.data() + offset, bytes.size() - offset);
					return m_matches.size() < MaxResults;
				};
				if (MemoryEngineValue::SearchesPattern(c))
					MemoryEngineValue::FindAligned(bytes.data(), bytes.size(), static_cast<size_t>(own), MemoryEngineValue::SearchPattern(c), base, align, consider);
				else
					for (size_t offset = first; offset < own && consider(offset); offset += align) {}
				if (m_matches.size() >= MaxResults)
				{
					m_overflow = true;
					FinishScan(_("Result limit reached (") + Count(MaxResults) + _("): the list holds the first matches; narrow the range or value"));
					return;
				}
			}
			else
			{
				ScanBlock block;
				block.base = base;
				block.own = static_cast<uint32_t>(own);
				const size_t slots = static_cast<size_t>((own + align - 1) / align);
				block.bits.assign((slots + 63) / 64, 0);
				for (size_t slot = first / align; slot < slots; ++slot)
				{
					const size_t offset = slot * align;
					if (offset < first || offset + m_width > bytes.size()) continue;
					block.bits[slot / 64] |= uint64_t{1} << (slot % 64);
					++block.count;
				}
				block.bytes = std::move(bytes);
				m_blockTotal += block.count;
				if (block.count) m_blocks.push_back(std::move(block));
			}
			m_segmentOffset += own;
			m_workDone += own;
			if (m_segmentOffset >= segment.size) { ++m_segmentIndex; m_segmentOffset = 0; }
		}
		else if (m_phase == ScanPhase::Next)
		{
			if (m_cursor >= m_matches.size()) { FinishScan(_("Next scan complete")); return; }
			// Read memory in windows: results are sorted, so neighbours share one read.
			std::vector<uint8_t> window;
			uint32_t windowBase = 0;
			const size_t stop = std::min(m_matches.size(), m_cursor + 65536);
			for (; m_cursor < stop; ++m_cursor)
			{
				const uint32_t address = m_matches[m_cursor];
				const size_t need = c.glob.empty() ? m_width : 1;
				if (window.empty() || address < windowBase || uint64_t{address} + need > uint64_t{windowBase} + window.size())
				{
					std::string error;
					window.resize(NextScanWindow);
					windowBase = address;
					if (!GuestMemory::Read(address, window.data(), window.size(), error))
					{
						window.resize(std::max<size_t>(m_width, 256));
						if (!GuestMemory::Read(address, window.data(), window.size(), error))
						{
							window.resize(m_width);
							if (!GuestMemory::Read(address, window.data(), window.size(), error)) { window.clear(); continue; }
						}
					}
				}
				const size_t offset = address - windowBase;
				const uint8_t* now = window.data() + offset;
				if (MemoryEngineValue::Test(c, now, window.size() - offset, m_previous.data() + m_cursor * m_width))
					Store(m_newMatches, m_newPrevious, address, now, window.size() - offset);
			}
			m_workDone = m_cursor;
		}
		else if (m_phase == ScanPhase::NextBlocks)
		{
			if (m_cursor >= m_blocks.size()) { FinishScan(_("Next scan complete")); return; }
			ScanBlock& old = m_blocks[m_cursor];
			ScanBlock block;
			block.base = old.base;
			block.own = old.own;
			block.bytes.resize(old.bytes.size());
			std::string error;
			if (GuestMemory::Read(old.base, block.bytes.data(), block.bytes.size(), error))
			{
				block.bits.assign(old.bits.size(), 0);
				for (size_t word = 0; word < old.bits.size(); ++word)
					for (uint64_t bits = old.bits[word]; bits; bits &= bits - 1)
					{
						const size_t slot = word * 64 + static_cast<size_t>(std::countr_zero(bits));
						const size_t offset = slot * align;
						if (MemoryEngineValue::Test(c, block.bytes.data() + offset, block.bytes.size() - offset, old.bytes.data() + offset))
						{
							block.bits[word] |= uint64_t{1} << (slot % 64);
							++block.count;
						}
					}
			}
			old.bytes.clear(); old.bytes.shrink_to_fit();                       // the next scan replaces it
			old.bits.clear(); old.bits.shrink_to_fit();
			if (block.count) m_newBlocks.push_back(std::move(block));
			m_workDone = ++m_cursor;
		}
	}
	if (m_workTotal) m_progress->SetValue(static_cast<int>(std::min<uint64_t>(1000, m_workDone * 1000 / m_workTotal)));
	m_scanSummary->SetLabel(m_phase == ScanPhase::Next ? Count(m_newMatches.size()) + _(" kept so far")
		: m_phase == ScanPhase::NextBlocks ? _("Next scan...")
		: m_phase == ScanPhase::First ? Count(m_matches.size()) + _(" found so far")
		: Count(m_workDone >> 20) + _(" MiB copied"));
}

void MemoryEngineWindow::FinishScan(const wxString& reason, bool cancelled)
{
	m_searchTimer.Stop();
	const ScanPhase phase = m_phase;
	m_phase = ScanPhase::Idle;
	if (phase == ScanPhase::Next)
	{
		if (!cancelled) { m_matches.swap(m_newMatches); m_previous.swap(m_newPrevious); }
		m_newMatches.clear(); m_newMatches.shrink_to_fit();
		m_newPrevious.clear(); m_newPrevious.shrink_to_fit();
	}
	else if (phase == ScanPhase::NextBlocks)
	{
		if (cancelled)
		{
			// Blocks already compared gave up their old copy; keep the ones not reached yet plus the new ones.
			std::vector<ScanBlock> kept = std::move(m_newBlocks);
			for (size_t i = m_cursor; i < m_blocks.size(); ++i) kept.push_back(std::move(m_blocks[i]));
			std::sort(kept.begin(), kept.end(), [](const ScanBlock& a, const ScanBlock& b) { return a.base < b.base; });
			m_blocks = std::move(kept);
		}
		else m_blocks = std::move(m_newBlocks);
		m_newBlocks.clear();
		m_blockTotal = 0;
		for (const auto& block : m_blocks) m_blockTotal += block.count;
	}
	else if (phase == ScanPhase::FirstSnapshot && cancelled)
	{
		m_blocks.clear();
		m_blockTotal = 0;
	}
	m_hasResults = !m_matches.empty() || !m_blocks.empty();
	// Few enough snapshot candidates left: switch to a plain list of addresses and previous values.
	if (!m_blocks.empty() && m_blockTotal <= MaxResults)
	{
		m_matches.clear();
		m_previous.clear();
		m_matches.reserve(static_cast<size_t>(m_blockTotal));
		m_previous.reserve(static_cast<size_t>(m_blockTotal) * m_width);
		for (const auto& block : m_blocks)
			for (size_t word = 0; word < block.bits.size(); ++word)
				for (uint64_t bits = block.bits[word]; bits; bits &= bits - 1)
				{
					const size_t offset = (word * 64 + static_cast<size_t>(std::countr_zero(bits))) * m_resultAlign;
					Store(m_matches, m_previous, block.base + static_cast<uint32_t>(offset), block.bytes.data() + offset, block.bytes.size() - offset);
				}
		m_blocks.clear();
		m_blocks.shrink_to_fit();
	}
	ShowResults();
	m_progress->SetValue(cancelled ? 0 : 1000);
	SetStatusText(reason + (m_overflow ? wxString() : wxString(" - ") + Count(ResultCount()) + _(" results")));
	ScanTypeChanged();
}

void MemoryEngineWindow::ShowResults()
{
	m_display.clear();
	if (!m_blocks.empty())
		for (const auto& block : m_blocks)
		{
			for (size_t word = 0; word < block.bits.size() && m_display.size() < MaxListedSnapshot; ++word)
				for (uint64_t bits = block.bits[word]; bits && m_display.size() < MaxListedSnapshot; bits &= bits - 1)
					m_display.push_back(block.base + static_cast<uint32_t>((word * 64 + static_cast<size_t>(std::countr_zero(bits))) * m_resultAlign));
			if (m_display.size() >= MaxListedSnapshot) break;
		}
	const size_t listed = m_blocks.empty() ? m_matches.size() : m_display.size();
	m_results->SetItemCount(static_cast<long>(listed));
	m_results->Refresh();
	if (!m_hasResults) m_scanSummary->SetLabel(_("No results"));
	else if (!m_blocks.empty())
		m_scanSummary->SetLabel(Count(m_blockTotal) + _(" results (snapshot; first ") + Count(listed) + _(" listed: narrow with Next scan)"));
	else
		m_scanSummary->SetLabel(Count(m_matches.size()) + _(" results") + (m_overflow ? _(" (limit reached)") : wxString()));
}

size_t MemoryEngineWindow::ResultCount() const
{
	return m_blocks.empty() ? m_matches.size() : static_cast<size_t>(m_blockTotal);
}

bool MemoryEngineWindow::Result(size_t index, uint32_t& address, const uint8_t*& previous) const
{
	if (m_blocks.empty())
	{
		if (index >= m_matches.size() || m_phase == ScanPhase::Next) return false;
		address = m_matches[index];
		previous = m_previous.data() + index * m_width;
		return true;
	}
	if (index >= m_display.size() || m_phase == ScanPhase::NextBlocks) return false;
	address = m_display[index];
	const auto block = std::upper_bound(m_blocks.begin(), m_blocks.end(), address, [](uint32_t value, const ScanBlock& b) { return value < b.base; });
	if (block == m_blocks.begin()) return false;
	const auto& owner = *std::prev(block);
	const size_t offset = address - owner.base;
	if (offset + m_width > owner.bytes.size()) return false;
	previous = owner.bytes.data() + offset;
	return true;
}

wxString MemoryEngineWindow::RegionName(uint32_t address) const
{
	for (const auto& region : m_regionNames)
		if (address >= region.address && uint64_t{address} < uint64_t{region.address} + region.size) return Text(region.name);
	return {};
}

void MemoryEngineWindow::AddResults(bool all)
{
	std::vector<size_t> rows;
	if (all) for (long i = 0; i < m_results->GetItemCount(); ++i) rows.push_back(static_cast<size_t>(i));
	else
		for (long item = m_results->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED); item >= 0;
			 item = m_results->GetNextItem(item, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED))
			rows.push_back(static_cast<size_t>(item));
	if (rows.empty()) { ShowError("Select results first (or use Add all listed)"); return; }
	size_t added = 0;
	for (const size_t row : rows)
	{
		if (m_watches.size() >= MaxWatches) break;
		uint32_t address{};
		const uint8_t* previous{};
		if (!Result(row, address, previous)) continue;
		Watch watch;
		watch.label = "Find " + m_resultType + " @ " + Hex(address).utf8_string();
		watch.expression = Hex(address).utf8_string();
		watch.type = m_resultType;
		std::vector<uint8_t> bytes;
		try { if (ReadDisplay(address, m_resultType, m_width, bytes)) watch.saved = FormatValue(m_resultType, bytes, false); }
		catch (const std::exception&) {}
		m_watches.push_back(std::move(watch));
		++added;
	}
	WatchesChanged();
	SetStatusText(Count(added) + _(" results added to the watch list") + (added < rows.size() ? _(" (watch limit is 1000)") : wxString()));
}
