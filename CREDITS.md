# Credits

Sunna OS stands on a great deal of other people's work. This page names all of it: the people and tools that made
Sunna OS, everything from outside that ships with it or is built into it, what it installs from Ubuntu, what it
downloads when someone asks for it, and the online services its apps can use. Each part keeps its own licence; the
licence files sit next to the code in this repository, and under `/usr/share/doc` on an installed system.

## Who made it

| Who | What |
|---|---|
| [Valkyrii070](https://github.com/Valkyrii070) | Created Sunna OS (called Huginn OS until December 2026), and decides what it is and how it looks |
| Claude, by [Anthropic](https://www.anthropic.com) (Claude Opus 5.5 and Claude Fable 5.2, through Claude Code) | Wrote most of the code, as the project's main coding agent |
| [Codex](https://openai.com/codex/), by OpenAI | Fixes in Sheets |
| Antigravity, by Google (with Gemini) | One shared, safe way for every app to save files, and reviews of the shared code |

The Huginn browser, Sunna OS's default browser, has [its own repository](https://github.com/Valkyrii070/Huginn).

## Built into the image from source

| What | Used for | Licence |
|---|---|---|
| [Smithay](https://github.com/Smithay/smithay) | The compositor's base. It started from Anvil, Smithay's example compositor | MIT |
| [xdg-desktop-portal-wlr](https://github.com/emersion/xdg-desktop-portal-wlr) | Screen sharing | MIT |
| [whisper.cpp](https://github.com/ggml-org/whisper.cpp) | Dictation and live captions | MIT |
| [libiamf and oar](https://github.com/AOMediaCodec/libiamf) (Alliance for Open Media) | Playing Eclipsa Audio (IAMF) | BSD-3-Clause-Clear, AOM Patent License 1.0 |
| [PipeWire](https://pipewire.org)'s Bluetooth plugin | Rebuilt with LHDC, on the person's computer, only when asked | MIT |
| [xwayland-satellite](https://github.com/Supreeeme/xwayland-satellite) | X11 apps in the earlier preview session (today's compositor runs Xwayland itself; the build script and patch are still here) | MPL-2.0 |

## Shipped in this repository

| What | Used for | Licence |
|---|---|---|
| Visual Studio Code's syntax grammars and language settings ([microsoft/vscode](https://github.com/microsoft/vscode), `extensions/`), in `apps/data/grammars` | Colouring code in Forge | MIT; many grammars come from other projects, each named in its folder's `cgmanifest.json`, with their licences in `ThirdPartyNotices.txt` |
| [U²-Net](https://github.com/xuebinqin/U-2-Net) (small model) by Xuebin Qin, Zichen Zhang, Chenyang Huang, Masood Dehghan, Osmar R. Zaiane and Martin Jagersand, as converted to ONNX by [rembg](https://github.com/danielgatis/rembg) (Daniel Gatis) | Select Subject in Easel | Apache 2.0 (the model); MIT (the conversion) |
| [unicode-emoji-json](https://github.com/muan/unicode-emoji-json) by Mu-An Chiou, from Unicode's emoji data | The emoji picker | MIT; Unicode License v3 |
| The [SADIE II](https://www.york.ac.uk/sadie-project/) database, University of York: the Neumann KU100 responses, as published in Google's [Resonance Audio](https://github.com/resonance-audio/resonance-audio) | 3D sound for headphones | Apache 2.0 |

Everything else in the repository was made for Sunna OS: the compositor's own code, the shell, the apps, the icons and
pointers (drawn in code), the logos, the painted scenes and live wallpapers (written as shaders), and the wipe
patterns in Clips.

**Worked out from other projects, with none of their code.** Devices talks to Razer devices with reports laid out as
the [OpenRazer](https://github.com/openrazer/openrazer) project worked them out (GPL-2.0); OpenRazer's driver was the
reference, not a part. Corsair headsets' reports come from recordings of Corsair's own software; their shape matches
the one [liquidctl](https://github.com/liquidctl/liquidctl) documents for Corsair's Commander Core.

## Built on the person's computer, only when asked

Sunna OS ships none of this; it's built on the computer that asks for it.

| What | Used for | Licence |
|---|---|---|
| Savitech's LHDC V5 encoder, from Google's [Android source](https://android.googlesource.com/platform/packages/modules/Bluetooth/) | LHDC for Bluetooth headphones | Apache 2.0 |
| [DBeidachazi/liblhdcv5](https://github.com/DBeidachazi/liblhdcv5) | A fallback copy of the same encoder; only the files whose hashes match Google's are used | Apache 2.0 |
| [FFmpeg](https://ffmpeg.org), with x264, x265 and fdk-aac | Media formats built on this computer | GPL 2.0 or later, with non-free parts (so it stays on that computer) |

## Fonts

| Font | By | Licence |
|---|---|---|
| [Inter](https://rsms.me/inter/) | Rasmus Andersson | SIL OFL 1.1 |
| [JetBrains Mono](https://www.jetbrains.com/lp/mono/) | JetBrains | SIL OFL 1.1 |
| [Noto](https://fonts.google.com/noto) (Sans, Serif, CJK and Color Emoji) | Google and the Noto project | SIL OFL 1.1 |
| Carlito and Caladea (metric matches for documents from other office suites) | Carlito: Łukasz Dziedzic; Caladea: Huerta Tipográfica | SIL OFL 1.1; Apache 2.0 |
| [Liberation](https://github.com/liberationfonts/liberation-fonts) | Red Hat | SIL OFL 1.1 |

## From Ubuntu's archive

Sunna OS is built on [Ubuntu](https://ubuntu.com) 26.04 LTS, by Canonical and the Ubuntu community, and installs these
from its archive (each under its own licence, in `/usr/share/doc/<package>/copyright`):

| Area | Projects |
|---|---|
| The system | The [Linux](https://kernel.org) kernel, [systemd](https://systemd.io), GRUB, shim, Plymouth, casper, NetworkManager, BlueZ, fwupd, AppArmor, ufw, UDisks, UPower, polkit, AccountsService, PackageKit, power-profiles-daemon, earlyoom, colord, ddcutil |
| Installing and keeping it safe | cryptsetup, btrfs-progs, ntfs-3g, os-prober, efibootmgr, squashfs-tools, e2fsprogs, dosfstools, exfatprogs |
| Graphics and windows | [Mesa](https://mesa3d.org), libinput, libseat, libdisplay-info, libxkbcommon, pixman, Xwayland, [xdg-desktop-portal](https://flatpak.github.io/xdg-desktop-portal/), [Flatpak](https://flatpak.org) |
| The shell and apps' base | [Qt 6](https://www.qt.io) and [Qt for Python (PySide6)](https://www.qt.io/qt-for-python), by The Qt Company and the Qt Project; [PyQt6](https://riverbankcomputing.com/software/pyqt/) and Qt WebEngine (Chromium) for the Huginn browser; [Python](https://www.python.org) |
| Sound and video | [PipeWire](https://pipewire.org) and WirePlumber, [FFmpeg](https://ffmpeg.org), [GStreamer](https://gstreamer.freedesktop.org), Opus, FLAC, fdk-aac, [MLT](https://www.mltframework.org) and [frei0r](https://github.com/dyne/frei0r) (Clips) |
| Music (Tempo) | [FluidSynth](https://www.fluidsynth.org) with Frank Wen's FluidR3 GM sound font, [LSP Plugins](https://lsp-plug.in), [Calf Studio Gear](https://calf-studio-gear.org), [x42 plugins](https://x42-plugins.com), [Dragonfly Reverb](https://michaelwillis.github.io/dragonfly-reverb/), [AVLDrums](https://x42-plugins.com/x42/x42-avldrums), [setBfree](https://setbfree.org), [Lilv](https://gitlab.com/lv2/lilv) |
| Pictures and documents | [OpenCV](https://opencv.org) (Easel), [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) (Scan), [Hunspell](https://hunspell.github.io) and its dictionaries, Enchant, NumPy, SciPy, Pillow, KImageFormats |
| Printing and scanning | [CUPS](https://openprinting.github.io/cups/) and cups-browsed (OpenPrinting), ipp-usb, [SANE](http://www.sane-project.org), sane-airscan |
| Virtual machines (Machines) | [QEMU](https://www.qemu.org), OVMF ([EDK II](https://github.com/tianocore/edk2)), [swtpm](https://github.com/stefanberger/swtpm) |
| Code (Forge) | [Git](https://git-scm.com) and Git LFS, [ripgrep](https://github.com/BurntSushi/ripgrep), [python-lsp-server](https://github.com/python-lsp/python-lsp-server), Pyflakes, autopep8, [debugpy](https://github.com/microsoft/debugpy), GDB, pytest, PyYAML, regex |
| AI and speech | [llama.cpp](https://github.com/ggml-org/llama.cpp) and ggml (Sunna AI on your computer), speech-dispatcher, [eSpeak NG](https://github.com/espeak-ng/espeak-ng) |
| Accessibility and typing | [Orca](https://gitlab.gnome.org/GNOME/orca) (screen reader), Maliit Keyboard, Squeekboard |
| Gaming | [gamescope](https://github.com/ValveSoftware/gamescope) and Steam's device rules (Valve), [MangoHud](https://github.com/flightlessmango/MangoHud), [GameMode](https://github.com/FeralInteractive/gamemode) (Feral Interactive) |
| Messages, sharing and the rest | [matrix-nio](https://github.com/matrix-nio/matrix-nio) and libolm (Messages), [FreeRDP](https://www.freerdp.com) (Screen Sharing), Avahi, ZBar (QR codes), [pyte](https://github.com/selectel/pyte) (Terminal), python-cryptography, Unicode's character data |
| More looks to choose from | GNOME's Adwaita icons and pointers, the elementary icon theme and the DMZ pointers, in Settings › Appearance, beside Sunna's own |

Alerts and notifications play the freedesktop.org sound theme's sounds (or KDE's Ocean theme's) when they're installed.

## Downloaded when someone chooses them

Under their own terms, and only when the person asks:

- Whisper speech models (OpenAI, MIT), from whisper.cpp's page on [Hugging Face](https://huggingface.co).
- AI models for Sunna AI on your computer: Gemma (Google, under the Gemma Terms of Use) and gpt-oss (OpenAI, Apache 2.0).
- [Argos Translate](https://github.com/argosopentech/argos-translate) (MIT) and its language packs, with [PyTorch](https://pytorch.org)'s CPU build (BSD-3-Clause), for Translate.
- [Godot Engine](https://godotengine.org) (MIT), from Godot's own build archive or Flathub, for Forge's game projects.
- Steam's [SteamCMD](https://developer.valvesoftware.com/wiki/SteamCMD) (Valve) and itch.io's [butler](https://itch.io/docs/butler/) (MIT), to ship games from Forge.
- Icon and pointer themes from [gnome-look.org](https://www.gnome-look.org) and store.kde.org, under each theme's licence.
- Apps from [Flathub](https://flathub.org), and extensions for Forge from [Open VSX](https://open-vsx.org).

## Online services the apps use

Only when they're used:

- **Maps:** map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL), its tiles and
  Nominatim search; routes from routing.openstreetmap.de, run by FOSSGIS.
- **Weather:** [Open-Meteo](https://open-meteo.com) (CC BY 4.0); place search from Open-Meteo's geocoding, built on
  [GeoNames](https://www.geonames.org) (CC BY 4.0).
- **Accounts** for Mail, Calendar and Contacts: Google, Microsoft (Outlook and Microsoft Graph) and iCloud, or any
  IMAP, CalDAV and CardDAV server.
- **Sunna AI online**, when it's set to an account: OpenAI, Anthropic (Claude), Google (Gemini), Microsoft Azure
  OpenAI, GitHub Models, or OpenRouter.
- **Podcasts:** Apple's podcast directory, for search.
- **Look Up:** a web search on [DuckDuckGo](https://duckduckgo.com).
- **App Store:** [Flathub](https://flathub.org)'s catalogue. **Forge:** [Open VSX](https://open-vsx.org).
- **Software Update:** this repository on [GitHub](https://github.com).

## Names

Ubuntu is a trademark of Canonical Ltd. Steam, Razer, Corsair, Xcode, Visual Studio Code, Final Cut Pro, Logic Pro,
DaVinci Resolve, Ableton Live, Photoshop, Illustrator and the other product names mentioned in this repository belong
to their owners. Sunna OS isn't affiliated with or endorsed by any of them; where the README compares an app to them,
it names what the app is working toward.
