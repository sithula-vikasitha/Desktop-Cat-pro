# Desktop Pet

Pixel cat that lives on your Windows desktop (always on top, transparent, never steals focus).

## Files
| File | What it does |
|---|---|
| `1. Start Cat.bat` | start Desktop Pet (installs Python automatically the first time if there is no DesktopPet.exe) |
| `2. Stop Cat.bat` | close Desktop Pet |
| `3. Add to Startup.bat` | Desktop Pet starts with Windows automatically (per-user Registry Run key, no admin prompt) |
| `4. Remove from Startup.bat` | undo that |
| `Build EXE (seller only).bat` | makes a minimal `Customer_Package/` with `setup.exe` - customers need no Python |

## Selling
Run `Build EXE (seller only).bat` once on your PC, zip the `Customer_Package` folder, send that to customers. The package contains only `setup.exe` and its customer guide; the Start Menu gets an uninstall shortcut during installation.

## Options (cat_pet.py)
`--floor-only` keeps autonomous roaming on the taskbar; mouse chase/follow can still leave the floor to reach the cursor. `--zoom=2` bigger. `extract_sprites.py --scale 0.8` rebuilds frames (needs pillow numpy scipy).

`--fps=120` (only with `--no-vsync`) custom frame rate, `--no-vsync` use timer instead of monitor-refresh sync.

## Smooth-motion features
Vsync-locked movement, velocity-based turning/braking, skid stop, walk/run bob, landing squash bounce, eased sleep breathing, blinking effects.

## v2 - what's new
* **Modern installer UI**: card-based installer with pixel cat preview, feature highlights, animated toggle switch for Windows startup, and live progress bar.
* **Modern right-click menu**: custom themed popup with dark plum header, live status badge, 2-column quick action pills, inline focus timer & size selectors, and smooth toggle switches.
* **Cleaner sprites**: broken frames fixed (holes in belly/legs, floor-shadow strips, the glitchy crouch frame). `clean_frames.py frames` re-runs the cleanup.
* **Mouse tracking**: she reacts to a busy cursor immediately (no waiting for the current activity to end), works on every monitor, never freezes on unreachable cursor spots.
* **Silent Windows startup**: right-click the cat and toggle *Start with Windows* to enable/disable per-user `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` startup without needing administrator permissions or showing permission prompts.
* Napping cat wakes only for a very close, busy cursor; she is sleepier at night; settings are remembered (`%APPDATA%\DesktopPet\settings.json`), errors go to `error.log` there instead of crashing.
