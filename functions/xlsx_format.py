"""
XLSX_FORMAT - Styling pass applied to output after ANALYZE

Formatting:
    - Frozen header row / leading columns (Code / Song Title / Artist)
    - autofilter & auto-fit column widths
    - Green<yellow<red color scale on the sheet's difficulty column(s)
    - Level (Easy/Medium/Hard/Expert) gets a fixed categorical fill
    - Raw diagnostic/formula-component columns are only present with EXTRA_METRICS = True
    - Key columns (hashes, RB3 song id, copies, games) are always present, hidden and unstyled

Per-sheet-group formatting:
fret sheets (Guitar/Bass/Keys), Drums, Vocals and Band each have their own column set (instruments.SHEET_PROFILES)

Fully data-driven off instruments.py, a few hardcoded things below (strictly formatting)
"""

import pandas as pd
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, NamedStyle, PatternFill, Side
from openpyxl.utils import get_column_letter

from functions import instruments

BODY_FONT = Font(name="Arial", size=10)
HEADER_FONT = Font(name="Arial", size=10, bold=True)
WHITE_FILL = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
THIN_BORDER = Border(*[Side(style="thin", color="A6A6A6")] * 4)
HEADER_ALIGN = Alignment(horizontal="center", vertical="center")

SCALE_GREEN = "C6EFCE"
SCALE_YELLOW = "FFEB9C"
SCALE_RED = "FFC7CE"

# RemapDiff/CalcTier being NaN means no Expert chart to anchor against (EMHX)
# D_2x/NoteCount_2x being NaN means no 2x-kick reading at this level (drums)
# Band rows are only written when RemapBandDiff/CalcBandTier are computable
# Column names are unique across sheet shapes
BLANK_PREDICATES = {
    'RemapDiff': pd.isna,
    'CalcTier': pd.isna,
    'D_2x': pd.isna,
    'NoteCount_2x': pd.isna,
}


# fixed per-level fill, lighter versions of RB's tier colors - a category, not a gradient
LEVEL_FILL_COLORS = {
    'Easy':   "C6EFCE",
    'Medium': "BDD7EE",
    'Hard':   "FFE5B4",
    'Expert': "FFC7CE",
}
LEVEL_COL = 'Level'

FREEZE_AT = "D2"  # keeps Code / Song Title / Artist visible

# Adds a green-yellow-red color scale for difficulty
def _diff_scale(ws, col_letter, rows):

    if not rows:
        return

    rows = sorted(rows)
    ranges = []
    start = prev = rows[0]
    for r in rows[1:]:
        if r == prev + 1:
            prev = r
            continue
        ranges.append((start, prev))
        start = prev = r
    ranges.append((start, prev))

    addr = " ".join(
        f"{col_letter}{a}" if a == b else f"{col_letter}{a}:{col_letter}{b}"
        for a, b in ranges
    )

    ws.conditional_formatting.add(
        addr,
        ColorScaleRule(start_type='min', start_color=SCALE_GREEN,
                        mid_type='percent', mid_value=50, mid_color=SCALE_YELLOW,
                        end_type='max', end_color=SCALE_RED)
    )


def _named_style(wb, name, **attrs):
    if name not in wb.named_styles:
        style = NamedStyle(name=name)
        for attr, value in attrs.items():
            setattr(style, attr, value)
        wb.add_named_style(style)
    return name


def _body_style(wb, is_scaled, is_float):
    name = f"FW_{'Scaled' if is_scaled else 'Body'}{'Float' if is_float else ''}"
    attrs = {'font': BODY_FONT}
    if is_float:
        attrs['number_format'] = '0.00'
    if is_scaled:
        attrs['border'] = THIN_BORDER
    return _named_style(wb, name, **attrs)


def style_sheet(ws, df, sheet_name):
    n_rows = df.shape[0]
    columns = list(df.columns)
    profile = instruments.SHEET_PROFILES[sheet_name]
    float_cols = profile.float_cols
    scaled_set = set(profile.scaled_cols)
    hidden_cols = profile.hidden_cols
    key_cols = set(instruments.KEY_COLS)
    wb = ws.parent

    blank_style = _named_style(wb, 'FW_Blank', font=BODY_FONT, border=THIN_BORDER, fill=WHITE_FILL)
    header_style = _named_style(wb, 'FW_Header', font=HEADER_FONT, alignment=HEADER_ALIGN)
    header_scaled_style = _named_style(wb, 'FW_HeaderScaled', font=HEADER_FONT,
                                        alignment=HEADER_ALIGN, border=THIN_BORDER)

    # one named style per level value, built once and reused across every row
    level_styles = {
        value: _named_style(wb, f'FW_Level_{value}', font=BODY_FONT,
                             fill=PatternFill(start_color=color, end_color=color, fill_type="solid"))
        for value, color in LEVEL_FILL_COLORS.items()
    }

    ws.freeze_panes = FREEZE_AT
    ws.row_dimensions[1].height = 20

    # style the header + every column's body in one pass, then add the color scale
    # key columns are hidden, so their body cells keep the default style
    for c, col_name in enumerate(columns, start=1):
        if col_name in key_cols:
            ws.cell(row=1, column=c).style = header_style
            continue
        is_scaled = col_name in scaled_set
        is_float = col_name in float_cols
        is_blank_checked = col_name in BLANK_PREDICATES
        is_level = col_name == LEVEL_COL

        ws.cell(row=1, column=c).style = header_scaled_style if is_scaled else header_style
        normal_style = _body_style(wb, is_scaled, is_float)

        if is_level:
            values = df[col_name].to_numpy()
            for i, r in enumerate(range(2, n_rows + 2)):
                ws.cell(row=r, column=c).style = level_styles.get(values[i], normal_style)

        elif is_blank_checked:
            predicate = BLANK_PREDICATES[col_name]
            values = df[col_name].to_numpy()
            real_rows = []
            for i, r in enumerate(range(2, n_rows + 2)):
                cell = ws.cell(row=r, column=c)
                if predicate(values[i]):
                    cell.style = blank_style
                else:
                    cell.style = normal_style
                    real_rows.append(r)
            if is_scaled:
                _diff_scale(ws, get_column_letter(c), real_rows)

        else:
            for r in range(2, n_rows + 2):
                ws.cell(row=r, column=c).style = normal_style
            if is_scaled:
                _diff_scale(ws, get_column_letter(c), list(range(2, n_rows + 2)))

    ws.auto_filter.ref = ws.dimensions

    # auto-fit column widths, hiding the raw NPS/VPS/formula columns
    for i, col_name in enumerate(columns, start=1):
        if col_name in key_cols:
            ws.column_dimensions[get_column_letter(i)].hidden = True
            continue
        lengths = df[col_name].apply(lambda v: 0 if pd.isna(v) else len(str(v)))
        longest = max(lengths.max(), len(col_name))
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest + 2, 6), 40)
        if col_name in hidden_cols:
            ws.column_dimensions[get_column_letter(i)].hidden = True