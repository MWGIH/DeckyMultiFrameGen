# Decky MultiFrameGen

Manage the best Decky frame gen add-ons all in one place: currently Decky Framegen (OptiScaler), MakoFG (MAKO) and HelixSR.

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin for the Steam Deck and other SteamOS
devices that puts three frame generation and upscaling tools in one place, so you can pick which one each game uses
without juggling several plugins:

- **OptiScaler** (from [Decky Framegen](https://github.com/xXJSONDeruloXx/Decky-Framegen)): upscaling and frame
  generation for DirectX 12 games. Per game, its FSR 4 files can be Valve's FSR 4.1.1 Deck build (the default), AMD's
  FSR 4.1.2 Lite (the small model AMD made for handheld chips, fetched from AMD's own driver installer, with a newer
  OptiScaler nightly that can pick it), Cyboman's faster Lossy / Lite Lossy builds for Steam Deck
  RDNA2 from [fsr4-shader-performance-overrides](https://github.com/zgauthier2000/fsr4-shader-performance-overrides)
  (single-player only), OptiScaler 0.9.5 (its newest official release) with AMD's FSR 4.1.2 full model, or stock
  OptiScaler 0.9.4 with FSR 4.0.2.
- **HelixSR** (from [HelixSR Manager](https://github.com/PeroTuncay/DeckyHelixSRManager)): DLSS and (from HelixSR
  3.0) FSR 4 upscaling networks on GPUs without them, on its own or through OptiScaler.
- **MAKO** (from [MAKO](https://github.com/eugeniosegala/MAKO)): frame generation, scaling and shaders as a Vulkan
  layer. From MAKO 5 its own MAKO FG frame generation needs nothing else; only the optional LSFG models and LS1
  scaling need [Lossless Scaling](https://store.steampowered.com/app/993090/Lossless_Scaling/) installed in Steam.
- **FSR4 Injector** (from [FSR4 Injector](https://github.com/Rayekkk/FSR4Injector)): AMD's own FSR 4.1 library in
  DirectX 12 games that ship FSR 3.1 or newer, through a small shim that tells it the GPU Proton can't report. On the
  Steam Deck (Van Gogh) it uses FSR 4's Lite model, which FSR4 Injector's author lists as beta, not yet tested there.
- **ANR FG** (from [Apex Neural Rendering](https://github.com/apex-compute/ANR), closed-source beta): neural frame
  generation that runs in place of DLSS frame generation, in DirectX 12 games that offer it. It comes with Apex's own
  OptiScaler build, so a game set to ANR FG doesn't use Decky Framegen's OptiScaler. Not yet tested on the Steam Deck.

See [CREDITS.md](CREDITS.md) for who made what.

**See it in action:** the [Gaming On Steam](https://www.youtube.com/@gaming_onsteam) YouTube channel tests this plugin on
the Steam Deck, with game-by-game results and performance updates.

## Status

**Version 1.2.0 is out.** Install it from the [latest release](https://github.com/MWGIH/DeckyMultiFrameGen/releases/latest)
(see [Install](#install)). What it does:

- Detects the game you're on: the running game, else the game page open in your library, else one you pick.
- Non-Steam games added to Steam work too (games added with "Add a non-Steam game", Heroic's, Lutris' or Nadare's
  "Add to Steam", store clients such as the EA app or Battle.net). The game's folder comes from the shortcut's .exe,
  from Heroic (Epic, GOG, Amazon, side-loaded), from Lutris or from Nadare (Flatpak or AppImage); for a store client, or when the guess is wrong, choose it
  with **Choose game folder** in the game's panel (while Use is Off). Launch options go into the shortcut, in front
  of whatever it already has, so a launcher's own arguments stay.
- Shows which backends are installed, including installs made by the original plugins.
- Remembers which backend each game should use.
- HelixSR: downloads the official release, runs HelixSR's own setup from the plugin (no Konsole), and installs
  or removes it per game with HelixSR's own installer (FSR drop-in or HelixSR Scaler), setting launch options
  when needed.
- OptiScaler: installs Decky Framegen's OptiScaler bundle (downloaded from the same upstream releases) and
  patches or unpatches games with Decky Framegen's own logic, setting launch options.
- MAKO: MAKO Decky's full controls (install, profiles, frame generation, scaling, shaders, Flatpak and Remote
  Play setup) inside this plugin, with the MAKO Renderer downloaded from MAKO's releases; choosing MAKO for a game
  adds MAKO's launcher to its launch options.
- Switching a game to another backend takes the previous one out of the game and restores its launch options.
- Choosing Use sets the game up by itself: OptiScaler is patched in or out, HelixSR (HelixSR Scaler, or OptiScaler
  + HelixSR) and FSR4 Injector go in or out, with no separate patch buttons. Every game file a backend replaces or
  deletes is kept aside first (OptiScaler: `<name>.b`; HelixSR: `<name>.original.dll` or its backup folder) and
  put back when the game's Use changes, and the backup is deleted once it's restored. Changing OptiScaler's proxy
  DLL or HelixSR's Method in the game's panel repatches straight away.
- OptiScaler + MAKO together: OptiScaler upscales in the game and MAKO's launcher goes into OptiScaler's launch
  options.
- HelixSR + MAKO together: HelixSR upscales in the game (its own install) and MAKO's launcher stays in the game's
  launch options.
- Backends checks that the MAKO Renderer is installed when MAKO is, and offers to install it if not.
- MAKO updates: a daily GitHub Actions job (`.github/workflows/mako-update.yml`, `scripts/update_mako.py`) merges
  each new MAKO Decky release in and publishes a MultiFrameGen release, which Check for updates then offers.
- Check for updates (Backends): updates this plugin through Decky's own installer, OptiScaler and MAKO to the
  versions this plugin brings, and HelixSR to its newest release. Newer OptiScaler or MAKO releases are
  listed too; they arrive with the next MultiFrameGen release.
- OptiScaler + HelixSR: HelixSR goes in as OptiScaler's FSR 3.X upscaler (OptiScaler.ini points FfxDx12Path at
  it), so the game's own files stay untouched. Use it in games whose anti-cheat blocks HelixSR's FSR drop-in
  (Easy Anti-Cheat in Gears of War: E-Day). Can be combined with MAKO.
- FSR4 Injector: installs FSR4 Injector's release and AMD's FSR 4 library from Backends (with
  updates under Check for updates), and the Use choices FSR4 Injector and FSR4 Injector + MAKO put it in the game
  with `WINEDLLOVERRIDES=amdxc64=n,b` in the launch options. AMD's FSR 4 watermark can be switched on per game
  (`FSR_WATERMARK=1`), and the game's panel shows whether FSR 4 ran in the last session.
- ANR FG: installs ANR FG's full package from its releases under Backends (updates under Check for updates, which
  also refresh the games it is in). The Use choice ANR FG runs the package's own installer in the game's .exe folder
  (it backs up and restores the proxy DLL and OptiScaler.ini there) and adds `WINEDLLOVERRIDES="dxgi=n,b"` (or
  `winmm` in Vulkan games). Turn on DLSS frame generation in the game. The game's panel sets ANR FG's model size.
  **ANR FG + HelixSR** also points ANR FG's OptiScaler at HelixSR's HLX FSR 4 (HelixSR 3.3 or newer) as its FSR 3.X
  upscaler: pick DLSS upscaling and DLSS frame generation in the game. Not yet tested on the Steam Deck.

If you also have MAKO Decky installed, keep only one of the two plugins enabled: both manage the same MAKO
Renderer install.

## OptiScaler: which proxy DLL to pick

A game never loads OptiScaler by itself. OptiScaler goes into the game's folder under the name of a Windows DLL the game
already loads (the "proxy DLL"), and Proton is told to load that copy instead of its own
(`WINEDLLOVERRIDES=<name>=n,b`, which the plugin puts in the launch options). Which name works depends on the game: it
has to be a DLL the game loads early, and one the game or its launcher doesn't mind being replaced.

| Proxy DLL | When to use it |
| --- | --- |
| `dxgi.dll` (default) | OptiScaler's recommended name and the one to try first. Every DirectX 11/12 game loads it. |
| `winmm.dll` | First fallback. Nearly every Windows game loads it (sound and timers), so it also works where `dxgi.dll` is the problem: the game ships its own `dxgi.dll`, another mod already uses that name, or the game crashes or won't start with it. |
| `version.dll` | Second fallback. Loaded by most games and launchers; a good choice when the game starts through a launcher. |
| `dbghelp.dll` | Loaded by games with crash reporters (many Unreal Engine games). Try it when the names above don't load OptiScaler. |
| `winhttp.dll`, `wininet.dll` | Loaded by games that go online at start (store, telemetry, news). Last resorts. |
| `OptiScaler.asi` | Only for games that already have an ASI loader (Ultimate ASI Loader); the loader loads OptiScaler. No launch option needed. |

If the game stops loading or crashes after patching, pick the next name under Proxy DLL in the game's panel (the plugin
repatches the game with it), in this order:
`dxgi.dll`, `winmm.dll`, `version.dll`, `dbghelp.dll`, `winhttp.dll`, `wininet.dll`. If the game starts but OptiScaler's
menu never appears, the game doesn't load that name: try the next one too. If none works, OptiScaler can't hook the
game; MAKO still can, since it works outside the game.

OptiScaler mainly targets DirectX 11/12 games. A Vulkan game may not start with OptiScaler as `dxgi.dll`.
Enshrouded is one: only `dbghelp.dll` worked there (the plugin picks it for Enshrouded by default) (`winmm.dll` and `version.dll` started the game without loading
OptiScaler). Source: OptiScaler's
[Manual Installation](https://github.com/optiscaler/OptiScaler/wiki/Manual-Installation) guide (it lists the supported
names and prefers `dxgi.dll`); the fallback order is this plugin's advice.

## HelixSR game compatibility

HelixSR has no official compatibility list (its README says only that other GPUs, drivers and games are untested), so
this one collects what is known. The plugin checks each game itself and says in the game's panel when HelixSR can't
work there (Vulkan, no FSR / DLSS / XeSS files, anti-cheat).

What decides whether a game can use HelixSR:

| Game | HelixSR |
| --- | --- |
| DirectX 12 with FSR 3.1 | FSR drop-in (select AMD FSR in the game) |
| DirectX 12 with DLSS, XeSS or FSR 2 | HelixSR Scaler, or OptiScaler + HelixSR |
| DirectX 12 with anti-cheat that checks game files (Easy Anti-Cheat) | OptiScaler + HelixSR only; the drop-in stops the game |
| Vulkan or DirectX 11 | HelixSR Scaler from HelixSR 3.0 (untested here); not supported before. From 3.3, Vulkan games run HLX DLSS natively with the **Build Vulkan kernels** option |
| DirectX 10 or older, native Linux | Not supported |

From HelixSR 3.0 the FSR drop-in is HLX FSR 4 (AMD's FSR 4 network on HelixSR's own pipeline). Its setup builds it from
one file of AMD's driver package, about 420 MB downloaded from AMD; when that fails, HelixSR Scaler still works and the
Backends panel offers to build HLX FSR 4 again. HelixSR 3.0 has no frame generation of its own (OptiScaler's and MAKO's
are unaffected). From HelixSR 3.3 HLX FSR 4 comes built, with no download from AMD.

**Build HelixSR** (on by default, a switch in Backends): HelixSR's setup downloads NVIDIA's DLSS DLL and builds the
upscaling network HLX DLSS and HelixSR Scaler run on, which takes a while. If you only use the FSR drop-in, turn it off:
HelixSR 3.3 or newer is then only downloaded (no setup, nothing from NVIDIA or AMD), games are offered only the FSR drop-in
(HLX FSR 4), HelixSR Scaler isn't put in by itself, and OptiScaler + HelixSR isn't offered. Turning it on later runs the
build. A network already built stays when you turn it off.

HelixSR 3.3 adds two optional extras, off by default, each a switch in Backends. HelixSR's setup builds them, with a
progress bar of its own for each:

- **Build Preset K**: NVIDIA's DLSS 4 Preset K network for HLX DLSS, sharper and a little slower (pick it in HelixSR
  Scaler's DLSS Upscaler list). It takes many minutes to build and is tested on AMD RDNA GPUs only; a game can freeze at
  start with Steam's overlay on. Switching it off takes it out of HelixSR.
- **Build Vulkan kernels**: HLX DLSS runs natively in Vulkan games instead of through HelixSR Scaler's DirectX 12
  bridge. The kernels are part of the network, so switching them on or off builds the network again, which takes a long
  time.

Games get either one when HelixSR is installed into them again.

OptiScaler + HelixSR uses HelixSR 1.9.3: from 2.0 HelixSR's DLL only runs inside its own OptiScaler build (HelixSR
Scaler), and the OptiScaler Decky Framegen installs (0.9.4) falls back to FSR 2.1.2 with it. The plugin sets 1.9.3 up
next to the newer release when needed.

### HLX DLSS speed settings (per game)

With HelixSR Scaler in a game (HelixSR 3.4 or newer), the game's panel sets HLX DLSS's two speed settings. HelixSR reads
them when the game starts, so restart the game after a change:

- **Network reuse (Balanced/Performance)**: `Default (exact)` runs the whole network every frame; `1:2` and `1:4` run its
  deeper layers every second or fourth frame. Faster, a little softer in fast motion; no effect at Ultra Performance. Keep
  `Default (exact)` with the Quality preset: there `1:4` visibly smears motion.
- **Ultra Performance network**: `Full` (default) has the network output the screen size; `Fast` outputs twice the render
  size and scales it to the screen, about 30% less GPU time at Ultra Performance, visibly softer.

The plugin writes `[Upscaling] DeepReuse` and `NetworkResolution` in `helixsr.ini` next to HelixSR's DLL and, for HelixSR
Scaler, the same `DeepReuse` in `OptiScaler.ini` `[HelixSR]` (the place HelixSR Scaler documents; it copies it to
`helixsr.ini` at every game start and keeps the other settings there). A game that also has Preset K gets both settings
in `k/helixsr.ini` too, the file the K network reads (`DeepReuse` sits under `[Network]` there). `Default` removes the
plugin's override (`DeepReuse=auto` in `OptiScaler.ini`), so HelixSR's own defaults apply.

Measured on an Ayaneo 2 (Radeon 680M, 15 W) in [fsr4-handheld's quality
scores](https://github.com/LaurensBosscher/fsr4-handheld/blob/main/research/2026-11-28-quality-scores.md): at 1200p
Balanced, `1:4` took 6.90 ms per frame vs 8.62 ms for the frame-skipping FSR 4 Lite build, with equal single-frame SSIM
against a native reference (`1:2` 7.53 ms, `exact` 8.28 ms). `NetworkResolution = fast` halved Ultra Performance's time
(4.20 ms vs 8.01 ms) but lost thin detail (SSIM 75 vs 86). A follow-up sweep (800p to 1200p x Quality / Balanced /
Performance / Ultra Performance, [details](https://github.com/LaurensBosscher/fsr4-handheld/blob/main/research/2026-11-28-hlxd-sweep.md))
found `1:4` 16-21% faster than `exact` at every size and preset, with the same picture at Balanced and Performance but
7-19 SSIM lower in motion at Quality. Steam Deck-like RDNA2 handhelds are expected to behave similarly; they weren't
measured.

Reports so far:

| Game | Way | Result | Source |
| --- | --- | --- | --- |
| Gears of War: E-Day | FSR drop-in | ❌ Easy Anti-Cheat splash, then a black screen | Steam Deck test for this plugin |
| Gears of War: E-Day | OptiScaler + HelixSR | ✅ Works, gets past Easy Anti-Cheat (select DLSS in the game, FSR 3.X in OptiScaler) | Steam Deck test for this plugin |
| Enshrouded | FSR drop-in, OptiScaler | ❌ HelixSR never loads (the game runs on Vulkan); OptiScaler works as `dbghelp.dll` (`dxgi.dll` stops the game loading; with `winmm.dll` or `version.dll` the game runs but OptiScaler doesn't load) | Steam Deck test for this plugin |
| Pragmata | not stated | ✅ 34 to 40 FPS, Steam Deck, performance mode | BlackHeart909, via [Wccftech](https://wccftech.com/helixsr-mod-dlss-3-7-steam-deck-amd-handhelds-faster-fsr-4/) |
| CONTROL Resonant | not stated | ✅ 35 to 40 FPS at 1080p, locked 60 at 720p, ROG Ally X | BlackHeart909, via [Wccftech](https://wccftech.com/helixsr-mod-dlss-3-7-steam-deck-amd-handhelds-faster-fsr-4/) |
| Hitman: World of Assassination | not stated | ✅ 35 FPS with DLSS Quality vs 17 with FSR 4, BC-250 at 4K | via [Wccftech](https://wccftech.com/helixsr-mod-dlss-3-7-steam-deck-amd-handhelds-faster-fsr-4/) |
| Diablo IV | FSR drop-in | ❌ Crashes on load | [HelixSR issue #1](https://github.com/lonewolf0622/HelixSR/issues/1) |
| Cyberpunk 2077 | HelixSR Scaler (HelixSR 2.0); MAKO alone | ✅ Runs | Steam Deck test for this plugin |
| Cyberpunk 2077 | FSR drop-in | ❌ The game's FSR 4 option disappears; the plugin doesn't offer the drop-in here | Steam Deck test for this plugin |
| Cyberpunk 2077 | OptiScaler, OptiScaler + HelixSR, OptiScaler + MAKO, OptiScaler + HelixSR + MAKO | ✅ Runs | Steam Deck test for this plugin |

Tried a game? Open an issue in this repository with the game, the way (FSR drop-in, HelixSR Scaler or OptiScaler +
HelixSR), the result, and the HelixSR log line from the game's panel.

## ReShade effects (per game)

Game options has a **Load ReShade** switch for games set to OptiScaler, HelixSR Scaler or ANR FG. OptiScaler loads
[ReShade](https://reshade.me) (`[Plugins] LoadReshade=true`, `ReShade64.dll` next to the game's .exe), so effects such
as sharpening (CAS, LumaSharpen), colour (Vibrance, Curves, Tonemap) and anti-aliasing (SMAA, FXAA) run on top of the
upscaler. In the game, hold **L1 + R1** and press **☰** to open ReShade's menu, then tick the effects you want.

- The first time, ReShade (the plain build, not the add-on build) is downloaded from reshade.me and a small set of
  effects from crosire/reshade-shaders and SweetFX. They stay in the plugin's folder; each game's `ReShade.ini` points
  at them.
- Not in games with anti-cheat: ReShade can get you banned online.
- HelixSR's plain FSR drop-in has no OptiScaler, so it can't load ReShade: use HelixSR Scaler.
- Switching it off removes the plugin's `ReShade64.dll`; `ReShade.ini` and `ReShadePreset.ini` stay, so your effects
  come back. A `ReShade64.dll` another tool put in the game (such as HDRDeck) is used as it is and never removed.
- Effects cost some FPS.

## FSR4 Injector game compatibility

[FSR4 Injector](https://github.com/Rayekkk/FSR4Injector) (by Rayekkk) gets AMD's own, unmodified FSR 4.1 upscaler running
under Proton. AMD's FSR 4 library loads under Proton but falls back to FSR 3, because it asks the Windows driver which GPU
it runs on and Wine has no answer. FSR4 Injector puts a small open-source stand-in for that driver DLL (`amdxc64.dll`)
next to the game, which gives AMD's library the real GPU family, so it picks its FSR 4 model the way it does on Windows.
Nothing on disk is patched: the game's own FSR 3.1 DLL stays, and AMD's library (`amdxcffx64.dll`, about 82 MB per game)
is fetched once from AMD's official driver package.

The plugin installs FSR4 Injector from its [releases](https://github.com/Rayekkk/FSR4Injector/releases) under Backends,
and the Use choices **FSR4 Injector** and **FSR4 Injector + MAKO** put it in a game. Pick **AMD FSR** in the game's
graphics settings; after you quit, the game's panel says whether FSR 4 ran. **Show all FSR4 Injector settings**, then
**Find games with FSR 3.1+**, lists the installed games it can work in.

What decides whether a game can use it:

| Game | FSR4 Injector |
| --- | --- |
| DirectX 12 with FSR 3.1 or newer (ships `amd_fidelityfx_dx12.dll`, `amd_fidelityfx_upscaler_dx12.dll` or `amd_fidelityfx_loader_dx12.dll`) | ✅ Supported: select AMD FSR in the game |
| FSR 2 or FSR 3.0 | ❌ Not supported: use OptiScaler |
| DLSS or XeSS only | ❌ Not supported: use OptiScaler or HelixSR |
| Vulkan, DirectX 11 or older, native Linux | ❌ Not supported |
| Anti-cheat (Easy Anti-Cheat, BattlEye and others) | ⚠️ Works the same, but adding DLLs to the game's folder can get you kicked or banned online. The game's panel warns |

The GPU matters too. AMD's FSR 4.1.2 only has models for some GPUs, per FSR4 Injector's README:

| GPU | FSR 4 model | Status upstream |
| --- | --- | --- |
| Radeon 880M / 890M (Ryzen Z2 Extreme, Ryzen AI 9 300) | Lite | Verified |
| **Steam Deck** (Van Gogh), Ryzen Z2 A | Lite | Beta, not tested yet |
| RX 6000 | RDNA2 model | Beta |
| RX 7000, Strix Halo | INT8 | Beta |
| RX 9000 | FP8 | Beta |
| Radeon 780M (Z1 Extreme) and others without a model | none | Refused: games stay on FSR 3 |

It needs Proton 11 or Proton Experimental.

Reports so far:

| Game | Device | Result | Source |
| --- | --- | --- | --- |
| Marvel's Spider-Man Remastered | Legion Go 2 (890M) | ✅ FSR 4 Lite 14.1 ms vs FSR 3 13.7 ms (about 3% slower, clearly sharper) | [FSR4 Injector README](https://github.com/Rayekkk/FSR4Injector#features) |
| HITMAN | Legion Go 2 (890M) | ✅ FSR 4 Lite confirmed (through OptiScaler, during FSR4 Injector's development) | [FSR4 Injector history](https://github.com/Rayekkk/FSR4Injector/commits/main) |
| Cyberpunk 2077 | Steam Deck | ❌ The game no longer offers FSR 3, so there's nothing to upgrade, and with FSR4 Injector in, the game's own FSR 4 option disappears. The plugin hides FSR4 Injector for it | Steam Deck test for this plugin |

Tried a game on the Deck? Open an issue in this repository with the game, what the game's FSR4 Injector panel said after
playing (FSR 4 active, not used, or not active and why), and whether the watermark showed.

## Install

On your Deck, in Decky's settings turn on **Developer mode**, then under **Developer** choose **Install Plugin from
URL** and enter:

```
https://github.com/MWGIH/DeckyMultiFrameGen/releases/latest/download/Decky-MultiFrameGen.zip
```

Or download `Decky-MultiFrameGen.zip` from the [latest release](https://github.com/MWGIH/DeckyMultiFrameGen/releases/latest)
and use **Install Plugin from ZIP** (on the Steam Machine, installs from URL can stall: use the ZIP there).

Test builds from other branches are published as the [`test` prerelease](https://github.com/MWGIH/DeckyMultiFrameGen/releases/tag/test).

### First start

With nothing installed yet, the panel opens with **Get started**: **Choose what to install** lists OptiScaler, FSR4
Injector, HelixSR, MAKO and ANR FG, with what each is for. With HelixSR ticked you're asked whether to build it. The ticked ones are
installed in one go with one progress bar, and one restart prompt comes at the end if MAKO or a built HelixSR needs it.
Later, **Install more options** (above Settings) opens the same list for whatever isn't installed.

A game's **Use** list also shows options whose backend isn't installed, marked "(not installed)": picking one installs
it, then sets the game to it.

## Releasing

Bump `version` in `package.json` and push to `main`: the build publishes release `v<version>` with the ZIP attached.

## Build

```sh
pnpm install
pnpm package        # builds out/Decky-MultiFrameGen.zip
pnpm typecheck
python3 -m unittest discover -s tests
# optional: HELIXSR_RELEASE_DIR=<extracted HelixSR release> runs HelixSR's real installer against test games,
# MULTIFG_NETWORK_TESTS=1 installs and patches OptiScaler end to end (downloads from upstream, needs 7z)
```

## Privacy: anonymous install count

MultiFrameGen lets us know it's installed on this device type. When the plugin is installed or updated (and at no other
time) it sends:

| Field | Example |
| --- | --- |
| install_id | a random ID made on your device |
| version | 1.15.0 |
| channel | main or test |
| device | Steam Deck OLED |
| os | SteamOS 3.7.13 |

It doesn't send your games, settings, Steam account or anything else that identifies you, and your IP address isn't
stored. Turn it off under Backends > Anonymous install count. Turning it off or
uninstalling the plugin marks this device's record as removed, and the record is permanently deleted 30 days later.
### Share FPS results (off unless you turn it on)

FPS results stay on your device unless you turn on **Share FPS results** (under the FPS line). Then, after each game
session with at least 2 minutes of gameplay counted, it shares: the Steam game (its app ID), the Use option and frame
gen setting (for example "OptiScaler + MAKO 2x"), the average and 1% low FPS, your device type and the plugin version. There's no
install ID, no Steam account, no settings, and no non-Steam games (their names can be personal), so results can't be
linked back to you or to each other. Your device also gets a random sharing key with its first result: it's never
stored with the results and only lets it read community results, and it's deleted when you turn sharing off (or
after 90 days without a shared result).

**Why it helps:** finding the best upscaler and frame gen combination for a game takes trial and error. With **Show
community FPS** on (only while you share), you see what others get with the same game and device next to your own
results, for example "72 FPS (you) · Community: 68 FPS (41 reports)". A result shows once it has 3 reports. The
per-game community totals (counts and averages, nothing about who sent them) are public, so other apps such as GOS
Companion can show them too.

The server code is in [telemetry/](telemetry/).

## License

[GPL-3.0-or-later](LICENSE). Upstream license texts are in [licenses/](licenses/).
