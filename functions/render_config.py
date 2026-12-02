"""
RENDER_CONFIG - Render colors, theme and figure settings, read by plot.py

'mode' in RENDER_DEFAULT picks the theme from RENDER_THEMES ("light" or "dark")
Edit to select a theme, change colors, sizes, etc
"""

RENDER_THEMES = {
    "light": {
        "figure_bg": "#FFFFFF",
        "axes_bg": "#FFFFFF",
        "text_color": "#1A1A1A",
        "muted_text_color": "#555555",
        "grid_color": "#000000",
        "spine_color": "#333333",
    },
    "dark": {
        "figure_bg": "#1E1E1E",
        "axes_bg": "#1E1E1E",
        "text_color": "#EAEAEA",
        "muted_text_color": "#AAAAAA",
        "grid_color": "#FFFFFF",
        "spine_color": "#CCCCCC",
    },
}

RENDER_DEFAULT = {
    "figsize": [16.0, 7.0],
    "dpi": 120,

    "mode": "dark",   # "light" or "dark" - causes plot to use selected values from RENDER_THEMES

    "color_d": "#B71FB7",
    "color_nps": "#127BC1", # Notes for 5 fret / Hands for drums / Syllables for vocals
    "color_vps": "#DD6C1B", # Variability for 5 fret / Travel for drums / Pitch for vocals
    "color_kps": "#2E9E5B", # Kicks for drums / Percussion for vocals

    "color_h1": "#FF4FA0",  # HARM 1
    "color_h2": "#3FD9D0",  # HARM 2
    "color_h3": "#F2D13A",  # HARM 3

    "linewidth": 1.5,
    "grid_alpha": 0.25,
    "title_size": 13,
    "label_size": 10,
    "tick_size": 9,

    "title_pad": 22,   # room for the metadata line between the title and the axes

    "fill_curves": True,
    "fill_alpha": 0.12,
}
