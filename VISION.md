# Where gpuos is going: a standalone gaming OS

**Developers wanted.** gpuos started as one person's idea of a "gamer's dream OS" for PCs with NVIDIA
graphics. It now works as a full-screen shell and a login session on top of KDE Plasma. The next step
is to turn it into something you install from a USB stick and that boots straight into gpuos, like
a games console. That's too big for one person, which is why this repository is public.

## What "standalone" should mean (and what it shouldn't)

Writing a new kernel and drivers from scratch isn't the goal. NVIDIA's driver only exists for Linux
and Windows, and drivers for Wi-Fi, audio, controllers and storage would take years. Valve made the
same call with SteamOS.

The realistic and more useful goal: **a Linux-based OS image whose entire user experience is gpuos.**

- Installs from a USB stick in a few clicks
- Boots straight into gpuos; no desktop, no login screen unless you want one
- NVIDIA driver and Steam included and working on first boot
- Updates itself safely in the background, with roll-back if an update breaks something
- Hard to break: the system is read-only and your games and settings live separately
- A "desktop mode" escape hatch for people who want a normal Linux desktop

The linux kernel, KWin compositor and NVIDIA driver stay underneath. gpuos is everything you see.

## Where it stands today

Working now (see [README](README.md)):

- Full-screen shell with library, Steam integration, automatic game mode, built-in Terminal, Browser,
  Files, Settings and NVIDIA GPU pages, full-screen apps with a RUNNING strip, the gx assistant
- A login session (`session/`) that runs only gpuos on top of KWin
- Window management through KWin scripting and a D-Bus API (`org.gpuos.Shell`)

Not done: everything that makes it an *OS* rather than an app you install yourself.

## Where help is needed most

Roughly in order of how much each one moves gpuos towards a real standalone OS.

### 1. An installable image (the big one)
Build a bootable, installable image with gpuos as the default session.
Good starting points, each with trade-offs worth discussing in an issue first:
- **Fedora Atomic / bootc** (the approach Bazzite and Universal Blue use): image-based, atomic updates
  and roll-back for free, good NVIDIA driver story
- **Arch + archiso** (SteamOS's base): rolling, flexible, more work to make updates safe
- **KDE Linux** (KDE's own image-based distro): closest to what gpuos already runs on

Deliverables: image build scripts in this repo, an ISO, auto-login into the gpuos session,
NVIDIA driver preinstalled, Steam (Flatpak) preinstalled.

### 2. Packaging gpuos itself
Today it's "clone and run `install-user.sh`". It needs a proper package (RPM/Arch package or Flatpak
for the shell, with the session files installed system-wide), and a sensible split between
code, defaults (`/usr/share/gpuos`) and user data (`~/.config/gpuos`).

### 3. Controller-first navigation
A console OS is used from the sofa. Gamepad navigation of the library, tabs, RUNNING strip and
menus; an on-screen keyboard; the controller's Guide button as "back to gpuos" (Meta+Esc today).

### 4. First-boot setup
Language, Wi-Fi, accounts (Steam, NVIDIA API key for gx), display and sound, in the gpuos look.

### 5. Updates and system settings
Update UI on top of whatever the image uses (rpm-ostree/bootc, etc.), storage management,
Bluetooth pairing, Wi-Fi passwords, so nobody ever needs KDE System Settings.

### 6. Beyond Steam
Recognise games from other launchers (Heroic, Lutris, emulators) for automatic game mode and the
library; per-game profiles (GPU power preset, which apps to move aside).

### 7. Hardware reach
Test on other NVIDIA cards, AMD CPUs (no P/E cores: game mode should adapt), multi-monitor and TVs.
Longer term: a Raspberry Pi 5 "mini" edition (no CUDA there) and an NVIDIA Jetson build, where the
CUDA experiments in this repo become relevant.

### 8. The CUDA experiments
`runtime.cu`, `jobs.cu` and `bigmem.cu` explore running more of the system on the GPU. They're
research, not part of the shell. If GPU-resident runtimes interest you, the README has the numbers
so far and where they win and lose.

## Ground rules that keep it a good OS

- **Measure before claiming speed.** Game-mode tweaks and GPU tricks get benchmarked (frame times,
  not feelings). Several ideas in this repo were tried and lost; the README says so.
- **Never touch what isn't yours.** gpuos only manages windows and processes it started, plus the
  background apps the user names. Keep it that way.
- **Ask before anything costly or irreversible.** Launching games from the assistant, quitting a game,
  changing display or GPU settings all confirm first, and display changes revert on their own.
- **Keep the look consistent.** Shared palette and fonts are in `shell/theme.py`.

## How to start

1. Read the README and run gpuos on a KDE Plasma 6 / Wayland machine with an NVIDIA card.
2. Pick an area above and open an issue saying what you'd like to do, especially for the image work,
   where the choice of base distro matters.
3. Small fixes and improvements can go straight to a pull request.

Thanks for having a look. Every bit of help gets gpuos closer to booting on someone else's PC.
