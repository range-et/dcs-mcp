# Joker 2 artwork

`joker2-card.png` is the original transparent 1254 × 1254 PNG generated for this
project with OpenAI's built-in image generation tool on 2026-11-24. It is the
mod-package graphic displayed in the project README. The master is copied without
modification from the generated result.

`joker2-icon.png` is a 128 × 128 RGBA reduction. `joker2.ico` contains 16, 24, 32,
48, 64, 128 and 256 pixel Windows icon representations. These are ordinary Pillow
13.0.0 format conversions/resizes of the master, with no creative alterations.
The PNG uses Lanczos resampling. Pillow is an artwork preparation tool, not a
runtime dependency.

The companion loads the packaged icons through `importlib.resources`. Tk applies
the icon to its window and child dialogs; Windows also receives the multi-size
ICO and the process AppUserModelID `range-et.Joker2`. The PNG is applied last:
setting Windows' default bitmap after it produced a generic shell icon in live
testing. The corrected order was visually verified on the main and Settings windows.
This changes the running
window/taskbar presentation, not the generic Python console launcher's executable
file icon. No existing companion process needs to be restarted during installation;
the artwork appears the next time a new companion window is opened.

## Generation prompt

Use case: logo-brand. Asset type: square application icon and matching mod-package
graphic for a flight-simulator companion called Joker 2. Create one original joker
playing card emblem, centered, upright with a slight playful tilt, isolated on a
genuinely transparent background. A rounded ivory card with a bold black outline,
a large stylized classic court-jester face wearing a two-tone red and black
three-point cap, bold simple geometric shapes, confident mischievous expression,
crisp clean flat illustration. Small J in the upper left card corner and a small 2
in the lower right. The face and hat dominate the card so the silhouette remains
legible at small app-icon sizes. Broad flat colors, strong contrast, generous
transparent margin, no tiny ornamental details, no shadows outside the card, no
additional text, no photorealism, no existing franchise or company logos. One
finished icon only, not a sheet or mockup.
