# ui/theme.py
# ---- Dashboard palette (CustomTkinter colors are (light, dark) pairs) ----
# One color language everywhere: green ok, amber in progress / warning,
# red problem, grey inactive. Dark values come from the approved mockup.
LEVEL_COLORS = {
    "green": {"fill": ("#eaf3de", "#1f5130"), "text": ("#27500a", "#c8f0c0"),
              "subtext": ("#3b6d11", "#a6d99c"), "bar": ("#639922", "#639922")},
    "amber": {"fill": ("#faeeda", "#5a3a08"), "text": ("#633806", "#fac775"),
              "subtext": ("#854f0b", "#ef9f27"), "bar": ("#ba7517", "#ba7517")},
    "red": {"fill": ("#fcebeb", "#5a1d1d"), "text": ("#791f1f", "#f7c1c1"),
            "subtext": ("#a32d2d", "#f09595"), "bar": ("#e24b4a", "#e24b4a")},
    "grey": {"fill": ("#f1efe8", "#2c2d30"), "text": ("#444441", "#d3d1c7"),
             "subtext": ("#5f5e5a", "#b4b2a9"), "bar": ("#888780", "#888780")},
}
SURFACE = ("#f3f3f1", "#17181a")      # window background
TILE = ("#ffffff", "#202124")         # tiles and footer buttons
MUTED_TEXT = ("#6b6b67", "#9a9a96")   # labels, timestamps
TEXT = ("#1c1c1a", "#e8e8e6")
DIVIDER = ("#dcdbd5", "#2c2d30")


def set_dark_mode(dark: bool) -> None:
    import customtkinter
    customtkinter.set_appearance_mode("dark" if dark else "light")
