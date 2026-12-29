"""The one look of every Excel file Atlas writes: a dark header row, thin borders, striped rows, a coloured status cell,
filters, a frozen header, landscape print on one page wide, and a page footer."""

INK, STRIPE, LINE = "1F2937", "FAF8F5", "D9D4CC"


def table_sheet(ws, header, rows, widths, fills=None, color_cols=(), freeze="A2", first_word=False, blank_none=False):
    """Fill `ws` with a header and rows. fills = {status word: colour}; a cell in color_cols whose text (or, with first_word,
    its first word) is in fills gets that colour, bold and centred. blank_none writes "" for a missing value."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    thin = Side(style="thin", color=LINE)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    fills = fills or {}
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF", name="Calibri", size=11), PatternFill("solid", fgColor=INK), box
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30
    for r in rows:
        ws.append(["" if v is None else v for v in r] if blank_none else r)
    for i, wd in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = wd
    for n, row in enumerate(ws.iter_rows(min_row=2), 2):
        for c in row:
            c.alignment, c.border, c.font = Alignment(wrap_text=True, vertical="top"), box, Font(name="Calibri", size=10)
            if n % 2 == 1:
                c.fill = PatternFill("solid", fgColor=STRIPE)
        for ci in color_cols:
            v = str(row[ci].value or "").lower()
            v = v.split(" ")[0] if first_word else v
            if v in fills:
                row[ci].fill, row[ci].font = PatternFill("solid", fgColor=fills[v]), Font(name="Calibri", size=10, bold=True)
                row[ci].alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
    ws.freeze_panes = freeze
    ws.auto_filter.ref = f"A1:{ws.cell(1, len(header)).column_letter}{max(ws.max_row, 2)}"
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    ws.oddFooter.center.text = "&A  -  page &P of &N"
    ws.sheet_view.zoomScale = 90
