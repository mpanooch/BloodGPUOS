<img src="shell/emblem.svg" width="96" alt="BloodGPUOS emblem">

# BloodGPUOS

*(formerly gpuos: commands, folders and the `gx` assistant keep the short name `gpuos`)*

A console-style gaming shell for PCs with NVIDIA graphics: Linux (the main target) and, in
early form, Windows 10/11. gpuos runs full screen on top of
KDE Plasma's window manager (KWin), either as an app on the KDE desktop or as its own login session,
and puts your games, apps, hardware and an AI assistant on one blood-red screen. There is also an
experimental BloodGPUOS Linux distro (Fedora Atomic) that boots straight into it: see
[BloodGPUOS distro](#bloodgpuos-distro-fedora-atomic).

![BloodGPUOS library](docs/screenshot-library.png)

> **Developers wanted:** the goal is a standalone, install-from-USB gaming OS built around gpuos.
> Read [VISION.md](VISION.md) for the plan and where help is needed.

> Early, experimental project. It runs on its author's PC (KDE Plasma 6 on Wayland, RTX 4070 Ti,
> Intel 12th-gen hybrid CPU). Expect rough edges on other setups — that's what contributors are for.

## Features

- **Library**: Steam games found automatically with their cover art; your own games and programs;
  apps such as Netflix, YouTube, Spotify and Discord with their own icons (**+ ADD**).
- **Game mode (automatic)**: when a game runs, it's pinned to the CPU's fast P-cores and the
  background apps you choose move to the E-cores at low priority. Switches off when you quit.
- **Built-in apps**, drawn in the gpuos theme and opened as tabs: Terminal, Browser (Qt WebEngine),
  Files, Settings (display, sound, network, gpuos options) and an NVIDIA GPU page (power presets,
  power limit, clocks, PCIe, video engines, programs using the GPU).
- **Full-screen apps** (Netflix etc.) open over gpuos and appear in the **RUNNING** strip.
  Leave full screen (F11), press **Meta+Esc**, or use the strip to get back.
- **gx assistant**: chat with NVIDIA Nemotron (hosted NVIDIA API). It can read hardware stats, list
  games and launch them in game mode (always asks first).
- **Login session**: pick "gpuos" on the login screen for a console-like PC.
- **CUDA experiments** in the repo root (see below).

## Requirements

- Linux with **KDE Plasma 6 on Wayland** (gpuos drives KWin through its scripting API)
- **NVIDIA GPU** with the proprietary driver (`nvidia-smi` must work)
- Python 3.11 or newer with `venv`
- Optional: Steam (Flatpak `com.valvesoftware.Steam`), Google Chrome (Flatpak `com.google.Chrome`,
  used for protected video like Netflix), `pkexec` for GPU power changes

## Install and run

```sh
git clone <this repository> gpuos
cd gpuos
./install-user.sh            # Python environment, fonts, `gx` command, app-menu entry
gx shell                     # or open "gpuos" from the app menu
```

Login session (optional, needs root once): `sudo ./session/install.sh`, then pick **gpuos** on the
login screen. Remove it with `sudo ./session/uninstall.sh`.

gx assistant: get a free key at https://build.nvidia.com and put it in `~/.config/gpuos/nvidia_api_key`
(or a `.env` file in the repo root containing the bare `nvapi-...` key — it's git-ignored).

## Windows (early)

gpuos also runs on Windows 10/11 as a full-screen app on top of Windows (it can't replace Windows'
own desktop the way the Linux login session does).

```powershell
git clone <this repository> gpuos
cd gpuos
powershell -ExecutionPolicy Bypass -File .\install-windows.ps1   # Python env, Start-menu + desktop shortcut, gx
```

Then start **gpuos** from the Start menu (or double-click `gpuos.cmd`). Needs Python 3.11–3.13
(`winget install Python.Python.3.12`) and the NVIDIA driver. Close it with Alt+F4 or the power button.

| Works on Windows | Not yet (Linux only for now) |
|---|---|
| Library with Steam games + cover art, your own games, web apps (Netflix etc. via Chrome or Edge app mode) | Game mode (P-core pinning, moving background apps aside) |
| NVIDIA GPU page: readings, presets, power limit (asks through a UAC prompt) | Outside apps inside gpuos tabs (uses KWin on Linux) |
| Built-in Browser, Files (Recycle Bin), Settings (gpuos options, About; Display/Sound/Network open Windows Settings) | Built-in Terminal |
| gx assistant, Steam Big Picture button | Persistence mode (NVIDIA supports it on Linux only), login session |

Everything platform-specific lives in `layer/hostos.py`. The Windows version is new and has only
been checked automatically (see `.github/workflows/windows-smoke.yml`), not yet on a gaming PC —
reports welcome. To try the Windows code paths on Linux: `GPUOS_FEATURES_OFF=all gx shell`.

## BloodGPUOS distro (Fedora Atomic)

`distro/` builds a whole operating system image that boots straight into BloodGPUOS, like a console.
It is based on [Universal Blue Aurora](https://getaurora.dev) (Fedora Atomic, KDE Plasma, NVIDIA open
driver), so it has a read-only system, updates as a whole image and can roll back a bad update.

| Included | |
|---|---|
| Base | Fedora Atomic (Aurora NVIDIA), the normal Fedora Linux kernel |
| Start-up | Auto-login straight into the BloodGPUOS session; KDE first-boot wizard skipped |
| Games | Steam (Flatpak) set up on first boot |
| Network | Wired, plus a Wi-Fi screen in BloodGPUOS Settings > Network |
| Escape hatch | Log out and pick "Plasma" for a normal KDE desktop |

```sh
distro/build.sh                       # build the image with Podman (no root)
sudo distro/make-disk.sh qcow2        # disk for a virtual machine -> distro/output/qcow2/disk.qcow2
distro/run-vm.sh                      # boot it in QEMU (no NVIDIA GPU inside the VM)
sudo distro/make-disk.sh iso          # USB installer -> distro/output/bootiso/install.iso
```

Status: **early test build.** It has booted in a virtual machine; the installer ISO has not yet been
tried on real hardware. Test images create the user `player` with the password `bloodgpuos` (set in
`distro/config.toml`): change it after installing (`passwd`), and change `config.toml` before building
an image for anyone else. Installing wipes the disk you choose, so try it on a spare drive.

## Project layout

| Path | What it is |
|---|---|
| `shell/gpuos_shell.py` | The full-screen shell: top bar, library, tabs, RUNNING strip, panels |
| `shell/wm.py` | Window management through KWin scripts + the `org.gpuos.Shell` D-Bus service |
| `shell/term.py` | Built-in terminal (pty + [pyte](https://github.com/selectel/pyte)) |
| `shell/browser.py` | Built-in browser (Qt WebEngine) |
| `shell/files.py`, `shell/settings.py` | Built-in file manager and settings |
| `shell/appart.py` | App tile artwork (Flatpak icons, site icons) |
| `shell/theme.py` | Shared palette and fonts |
| `layer/hostos.py` | Platform layer: every Linux/Windows difference (folders, Steam, admin prompts, readings) |
| `install-windows.ps1`, `gpuos.cmd`, `requirements-windows.txt` | Windows install and launcher |
| `layer/play.py` | Game mode: P/E-core pinning, background app demotion, Steam game detection |
| `assistant/gx.py` | gx assistant + `gx` command line (`gx play`, `gx games`, `gx shell`) |
| `session/` | Login-session scripts |
| `engine/` | Blood CUDA engine: Blood code driving a CUDA library (`engine/build.sh`) |
| `runtime.cu`, `jobs.cu`, `bigmem.cu` | CUDA experiments |

### Scripting gpuos from outside

gpuos owns the D-Bus service `org.gpuos.Shell` at `/Shell`:

```sh
qdbus6 org.gpuos.Shell /Shell org.gpuos.Shell.openApp Terminal   # or Browser, Files, Settings, a library app name
qdbus6 org.gpuos.Shell /Shell org.gpuos.Shell.selectTab LIBRARY
qdbus6 org.gpuos.Shell /Shell org.gpuos.Shell.closeTab TERMINAL
qdbus6 org.gpuos.Shell /Shell org.gpuos.Shell.homePressed         # same as Meta+Esc
```

## How the window management works

Wayland doesn't let one app embed another's window, so gpuos asks KWin to do it. A persistent KWin
script reports window events to gpuos over D-Bus and registers Meta+Esc; gpuos sends short one-shot
scripts that place windows inside the page frame (tab apps), make library apps full screen, minimise
and close them. Only windows gpuos launched itself are managed. gpuos is kept below other windows only
while a tab app is showing, so KWin never draws it over that app.

Lessons learned (worth knowing before you change `wm.py`):
- KWin's `/Scripting/ScriptN` numbers shift as scripts unload — use `Scripting.start()`, not `ScriptN.run`.
- KWin reuses a script loaded from the same file path — write each persistent script to a fresh path.
- Chrome in full screen can block global shortcuts, so leaving full screen also returns to gpuos.

## Blood CUDA engine

`engine/` is written in [Blood](https://github.com/anomalyco/blood), a new pre-alpha systems language
(Rust's space, built for AI coding agents), and calls a small CUDA library through Blood's C FFI
(`extern service` in `engine/main.blood`, `ffi:` block in `engine/package.blood`).

```sh
# needs nvcc, Blood (curl -fsSL https://blood-lang.org/install.sh | sh) and Clang 16+ (sudo apt install clang lld)
engine/build.sh                     # -> engine/bloodgpu
engine/bloodgpu 1048576 600         # objects, frames
```

It moves N bouncing objects for F frames on the GPU (CUDA, one kernel launch per frame) and on one CPU
core (pure Blood, same maths), then checks every final position matches exactly (`--fmad=false`).
Exit code 0 = they match. The engine is in the Library ("Blood CUDA Engine") and the gx assistant can
run it (`engine_bench`). Blood is pre-alpha: its syntax changes between releases, so pin the version
(built with 0.0.28).

### How fast is it

Measured 1 Jan 2027 on an RTX 4070 Ti (12 GB, 48 MB L2 cache) against one core of an Intel 12th-gen
CPU, 600 frames unless noted. Every run: 0 positions differ between GPU and CPU.

| Objects | GPU per frame | Blood CPU per frame | GPU faster by |
|---|---|---|---|
| 65,536 | 1.8 µs | 22.7 µs | ~12x |
| **1,048,576** | **8.4–8.8 µs** | **440–474 µs** | **52–56x** (3 runs) |
| 16,777,216 (100 frames) | 918 µs | 10,515 µs | ~11x |

The speed-up is biggest in the middle. With few objects the GPU spends most of its time starting each
frame; with 16 million objects (256 MB) the data no longer fits in the card's cache and every frame
waits on video memory. The same CPU loop written in C (clang -O3) took 542 µs at 1,048,576 objects,
so Blood's CPU code is about as fast as C. These are numbers for this engine test, not for games in
general: BloodGPUOS doesn't make existing games run faster by this much.

### The techniques behind the speed

- **One GPU thread per object.** 1,048,576 objects run as 4,096 blocks of 256 threads, all at once,
  where the CPU core visits them one by one.
- **Structure of arrays.** Positions and velocities sit in four separate arrays (`x`, `y`, `vx`,
  `vy`), so neighbouring threads read neighbouring memory and each memory fetch serves a whole group
  of threads.
- **Data stays on the GPU.** The world is copied to the card once, runs every frame there, and is
  copied back once at the end. Reading results back every frame is ~6x slower (`jobs.cu`).
- **Fits in the L2 cache.** At 1 million objects the working set is 16 MB, inside the card's 48 MB L2,
  which is why that size gets the 52–56x. At 16 million it spills to VRAM and drops to ~11x.
- **Back-to-back launches.** All 600 frame launches are queued without waiting, and timed with CUDA
  events on the GPU itself, so the CPU never stalls the GPU between frames.
- **Identical maths, checked.** `--fmad=false` stops the GPU fusing multiply-add, so its floating-point
  results match the CPU bit for bit; the test fails if a single position differs.
- **Blood to CUDA with no glue layer.** Blood calls the CUDA library directly through its C FFI
  (`extern service Gpu`), so the launch path is as short as calling CUDA from C.

## CUDA experiments

Build with `nvcc -O2 -arch=sm_89` (adjust the architecture for your GPU).

- `runtime.cu` — a persistent kernel fed through a host-memory mailbox. ~1.3x throughput of plain
  launches for small tasks, but slower round trips (PCIe crossings).
- `jobs.cu` — a game-frame job system that runs entirely on the GPU. The queue versions lose to plain
  launches; the version with one cooperative kernel and a hand-written grid barrier ties on large
  worlds and is ~1.2–1.4x faster on small ones, ~6x faster than reading a result back every frame.
- `bigmem.cu` — the GPU using system RAM through CUDA managed memory: works (20 GB on a 12 GB card)
  but ~38x slower than VRAM.

## Known limitations / ideas for contributors

- Only tested on KDE Plasma 6 / Wayland with one NVIDIA card.
- Automatic game mode recognises Steam games (and games started from the library) only.
- The built-in Browser can't play DRM video (no Widevine), so those sites use Chrome's app mode.
- Fan control and clock offsets aren't available (NVIDIA only offers them under X11).
- Ideas: controller navigation, a gpuos store/launcher for non-Steam stores, per-game profiles,
  a Raspberry Pi 5 "mini" edition, a NVIDIA Jetson build for the CUDA side.

## Trademarks

BloodGPUOS is an independent project, not affiliated with or endorsed by NVIDIA, Valve or any app vendor.
The BloodGPUOS emblem (`shell/emblem.svg`, a blood drop on a GPU chip) is the project's own artwork,
under the same MIT licence. NVIDIA and GeForce are trademarks of NVIDIA Corporation and appear only as
text ("Powered by NVIDIA GeForce RTX"). App icons are fetched
from each app or website on the user's own machine.

## License

MIT — see [LICENSE](LICENSE). The bundled fonts (Rajdhani, Exo 2) are under the SIL Open Font License
(`shell/fonts/OFL-*.txt`).
