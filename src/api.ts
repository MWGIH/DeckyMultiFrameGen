import { callable } from "@decky/api";

export type BackendId = "optiscaler" | "helixsr" | "mako" | "fsr4injector" | "anrfg";
export type GameChoice =
  | "none"
  | "optiscaler"
  | "helixsr"
  | "mako"
  | "optiscaler+mako"
  | "helixsr+mako"
  | "optiscaler+helixsr"
  | "optiscaler+helixsr+mako"
  | "fsr4injector"
  | "fsr4injector+mako"
  | "anrfg"
  | "anrfg+helixsr";

export type Backend = {
  id: BackendId;
  name: string;
  plugin: string;
  repo: string;
  kind: string;
  installed: boolean;
  version: string | null;
  path?: string;
  releases?: string[];
  lossless_scaling?: boolean;
  renderer_installed?: boolean;
  notes?: string[];
  error?: string;
};

export type GameSummary = { appid: string; name: string; non_steam?: boolean };

export type GameDetail = {
  ok: boolean;
  message?: string;
  appid?: string;
  name?: string | null;
  installed?: boolean;
  install_path?: string | null;
  backend?: GameChoice;
  choices?: GameChoice[];
  all_choices?: GameChoice[];
  upscalers?: string[] | null; // what the game ships (FSR 3.1+, DLSS, ...); null when its files couldn't be read
  files?: string[] | null; // the game's .exe and upscaler files, relative to its folder
  running_exes?: string[];
  notes_key?: string | null; // a non-Steam game known by its .exe: its key in GAME_NOTES // Windows programs running now (as Wine sees their paths)
  hidden?: { choice: GameChoice; needs: string[]; reason?: string | null }[];
  non_steam?: boolean; // a non-Steam game added to Steam
  folder_source?: "shortcut" | "heroic" | "lutris" | "nadare" | "picked" | null; // where its folder came from
  launcher?: string | null; // what starts it when it isn't the game's own .exe (Heroic, EA app, ...)
  browse_start?: string | null; // where the folder picker opens
};

export const getBackends = callable<[], Backend[]>("get_backends");
export const pluginVersion = callable<[], string>("plugin_version");
export const listInstalledGames = callable<
  [],
  { ok: boolean; message?: string; games: GameSummary[] }
>("list_installed_games");
export const getGame = callable<[appid: string], GameDetail>("get_game");
export const setGameFolder = callable<
  [appid: string, folder: string],
  { ok: boolean; error?: string; folder?: string | null; use_reset?: boolean }
>("set_game_folder");
export const setGameBackend = callable<
  [appid: string, backend: GameChoice, current_launch_options: string | null, dll_name: string],
  {
    ok: boolean;
    message?: string;
    backend?: GameChoice;
    removed?: string[];
    launch_options?: string | null;
    helix_in_opti?: HelixInOptiResult | null;
    fsr4?: Fsr4Result | null;
    // HelixSR put in on choosing HelixSR / HelixSR + MAKO (null when it was already in). skipped "anticheat": not
    // put in because the game has anti-cheat (Game options offers it, with a warning)
    helix?: { ok: boolean; error?: string; route?: string; skipped?: "anticheat"; anticheat?: string[] } | null;
    // OptiScaler patched in on choosing a choice with it (null when it already was or isn't installed)
    opti?: { ok: boolean; error?: string; dll_name?: string } | null;
    // ANR FG put in on choosing it (null when it already was or isn't installed)
    anr?: { ok: boolean; error?: string; proxy?: string } | null;
  }
>("set_game_backend");
export const logError = callable<[message: string], void>("log_error");

// --- MAKO (its own panel calls mako_* through src/mako/api/makoApi.ts) ---

export const makoGames = callable<[], string[]>("mako_games");
export const makoGameLaunchOptions = callable<
  [current_launch_options: string, enable: boolean, appid?: string],
  {
    ok: boolean;
    error?: string;
    installed: boolean;
    launch_options?: string;
    enabled?: boolean;
    runner?: string;
    // MAKO is kept out of the game's own launcher (XIVLauncher for FINAL FANTASY XIV)
    game_only?: boolean;
  }
>("mako_game_launch_options");

// --- HelixSR ---

export type HelixRelease = {
  tag: string;
  name: string;
  url: string;
  size?: number;
  prerelease: boolean;
};

export type HelixJob = {
  state: "running" | "succeeded" | "failed";
  phase: "download" | "verify" | "extract" | "setup";
  tag: string;
  size?: number;
  downloaded?: number;
  error?: string | null;
  setup_percent?: number | null; // HelixSR's setup: its network build bar, null before the build starts
  setup_step?: string | null;
  // the optional extras this run builds, and how far each is
  extras?: HelixExtra[];
  extras_progress?: Partial<Record<HelixExtra, HelixExtraProgress>>;
  // Build HelixSR was off: the release was only downloaded (HLX FSR 4 came built), its setup didn't run
  no_build?: boolean;
};

export type HelixStatus = {
  job: HelixJob | null;
  log: string[];
  local: string[];
  active: string | null;
  active_ready: boolean;
  // false: the release has HLX FSR 4 (HelixSR 3.0 on) and its setup didn't build it
  active_hlx?: boolean | null;
  latest: HelixRelease | null;
  update_available: boolean;
  // pre-releases offered as updates (off by default), and a pre-release newer than the newest stable release
  prereleases?: boolean;
  newer_prerelease?: string | null;
  // optional extras of HelixSR's setup (HelixSR 3.3 on): switched on, offered by the release in use, built
  extras?: Record<HelixExtra, { on: boolean; available: boolean; built: boolean }>;
  // Build HelixSR (on by default); the release in use isn't built but gives games the FSR drop-in (HLX FSR 4)
  build?: boolean;
  active_fsr?: boolean;
};

export type HelixExtra = "preset_k" | "vulkan";

export type HelixExtraProgress = {
  percent: number | null;
  step: string;
  state: "waiting" | "building" | "done" | "failed";
};

export type HelixRoute = "direct" | "scaler";

export type HelixGame = {
  ok: boolean;
  error?: string;
  found?: boolean;
  name?: string;
  route?: string | null;
  ways?: HelixRoute[];
  // ways testing found break this game (not offered), with why
  hidden_ways?: Partial<Record<HelixRoute, string>>;
  current?: string | null;
  installed?: boolean;
  label?: string;
  anticheat?: string[];
  scaler_name?: string | null;
  opti_logging?: boolean | null;
  launch_options_now?: string | null;
  graphics?: "vulkan" | null;
  // HelixSR's version in the game, and whether it's older than the release in use (installing again updates it)
  installed_version?: string | null;
  outdated?: boolean;
  runtime_log?: { path: string; modified: number; lines: string[] } | null;
  in_game?: string;
  launch_options?: string | null;
  release?: string;
  log?: string[];
};

export const helixsrStatus = callable<[], HelixStatus>("helixsr_status");
export const helixsrLog = callable<
  [lines?: number],
  { path: string; lines: string[] }
>("helixsr_log");
export const helixsrInstall = callable<
  [tag?: string],
  { ok: boolean; error?: string; tag?: string }
>("helixsr_install");
export const helixsrSetPrereleases = callable<
  [on: boolean],
  { ok: boolean; prereleases: boolean }
>("helixsr_set_prereleases");
export const helixsrSetBuild = callable<
  [on: boolean],
  { ok: boolean; error?: string; build?: boolean; started?: boolean }
>("helixsr_set_build");
export const helixsrSetExtra = callable<
  [name: HelixExtra, on: boolean],
  {
    ok: boolean;
    error?: string;
    started?: boolean;
  }
>("helixsr_set_extra");
export const helixsrRemove = callable<
  [],
  { ok: boolean; error?: string; removed?: string[] }
>("helixsr_remove");
export const helixsrGameStatus = callable<[appid: string], HelixGame>(
  "helixsr_game_status",
);
export const helixsrInstallGame = callable<
  [appid: string, route: string, current_launch_options: string],
  HelixGame & { removed?: string[]; base_launch_options?: string | null }
>("helixsr_install_game");
export type OptiFsr4Files =
  | "deck"
  | "lite"
  | "lossy"
  | "lite-lossy"
  | "opti095"
  | "plain";
export type OptiFsr4State = {
  ok: boolean;
  error?: string;
  files: OptiFsr4Files;
  // what the game can be set to: Lite-like options only where they can work (or when already set)
  options: OptiFsr4Files[];
  // why Lite-like options can't work in the game, or null
  lite_unfit: string | null;
};
export const optiscalerFsr4Files = callable<[appid: string, files?: OptiFsr4Files], OptiFsr4State>(
  "optiscaler_fsr4_files",
);
export const optiscalerLogging = callable<
  [appid: string, on?: boolean],
  {
    ok: boolean;
    logging?: boolean | null;
    path?: string;
    log?: { lines: string[]; modified: number } | null;
    error?: string;
  }
>("optiscaler_logging");
export const helixsrScalerLogging = callable<
  [appid: string, on: boolean],
  { ok: boolean; logging?: boolean | null; error?: string }
>("helixsr_scaler_logging");
export type HelixFgStatus = {
  ok: boolean;
  error?: string;
  // HelixSR's frame generation is in the game (OptiScaler/custom/HelixSR-FG)
  available?: boolean;
  enabled?: boolean | null;
  // why it can't be switched on here (anti-cheat, MAKO in the game's choice), or null
  blocked?: string | null;
  streamline?: { version: string | null; missing: string[] };
  log?: {
    path: string;
    modified: number;
    lines: string[];
    started: boolean;
  } | null;
};
export const helixsrFg = callable<[appid: string, on?: boolean], HelixFgStatus>(
  "helixsr_fg",
);
export type HlxDeepReuse = "default" | "exact" | "1:2" | "1:4";
export type HlxNetworkResolution = "default" | "full" | "fast";
export type HlxDlss = {
  ok: boolean;
  error?: string;
  route?: "scaler" | "direct" | "optiscaler";
  // helixsr.ini next to HelixSR's DLL (and OptiScaler.ini for a Scaler install's DeepReuse)
  ini?: string;
  ini_exists?: boolean;
  opti_ini?: string | null;
  deep_reuse?: HlxDeepReuse;
  network_resolution?: HlxNetworkResolution;
};
// HLX DLSS's speed settings (HelixSR 3.4+): [Upscaling] DeepReuse / NetworkResolution in helixsr.ini. Read when both
// values are left out; "default" removes the override.
export const helixsrDlss = callable<
  [appid: string, deep_reuse?: HlxDeepReuse | "", network_resolution?: HlxNetworkResolution | ""],
  HlxDlss
>("helixsr_dlss");
export const helixsrFixStreamline = callable<
  [appid: string],
  { ok: boolean; error?: string; added?: string[]; missing?: string[] }
>("helixsr_fix_streamline");
export const helixsrUninstallGame = callable<[appid: string], HelixGame>(
  "helixsr_uninstall_game",
);

// HelixSR as a mod inside OptiScaler (OptiScaler's FSR 3.1 upscaler is HelixSR)
export type HelixInOptiResult = {
  ok: boolean;
  error?: string;
  installed?: boolean;
  removed?: boolean;
};
export type HelixInOpti = {
  ok: boolean;
  error?: string;
  patched?: boolean;
  installed?: boolean;
  ini_ok?: boolean;
  helixsr?: string | null;
  active?: string | null;
  needs?: string | null;
  runtime_log?: { lines: string[]; modified: number } | null;
};
export const helixsrOptiStatus = callable<[appid: string], HelixInOpti>(
  "helixsr_opti_status",
);
export const helixsrOptiAdd = callable<[appid: string], HelixInOptiResult>(
  "helixsr_opti_add",
);
export const helixsrOptiRemove = callable<[appid: string], HelixInOptiResult>(
  "helixsr_opti_remove",
);

// --- OptiScaler (Decky Framegen) ---

export type OptiStatus = {
  exists: boolean;
  version?: string | null;
  selected_fsr4_variant?: string | null;
  selected_fsr4_variant_label?: string | null;
  install_manifest_present?: boolean;
  legacy?: boolean;
  job?: OptiJob | null;
};

export type OptiJob = {
  state: "running" | "done" | "failed";
  phase: "download" | "install";
  asset: string | null;
  downloaded: number;
  size: number;
  message: string | null;
};

export type OptiResult = {
  status: string;
  message?: string;
  output?: string;
  version?: string;
};

export type OptiGame = {
  status: string;
  message?: string;
  name?: string;
  install_found?: boolean;
  patched?: boolean;
  dll_name?: string | null;
  fsr4_variant?: string | null;
  fsr4_variant_label?: string | null;
  optiscaler_version?: string | null;
};

export type OptiPatch = OptiResult & {
  launch_options?: string;
  original_launch_options?: string;
  removed?: string[];
  helix_in_opti?: HelixInOptiResult;
};

export const optiscalerStatus = callable<[], OptiStatus>("optiscaler_status");
export const optiscalerInstall = callable<[], OptiResult>("optiscaler_install");
export const optiscalerUninstall = callable<[], OptiResult>(
  "optiscaler_uninstall",
);
export const optiscalerGameStatus = callable<[appid: string], OptiGame>(
  "optiscaler_game_status",
);
export const optiscalerPatchGame = callable<
  [appid: string, dll_name: string, current_launch_options: string],
  OptiPatch
>("optiscaler_patch_game");
export const optiscalerUnpatchGame = callable<[appid: string], OptiPatch>(
  "optiscaler_unpatch_game",
);

// --- FSR4 Injector ---

export type Fsr4Gpu = {
  arch: string;
  model: string | null;
  model_name: string;
  verified: boolean;
};

export type Fsr4Job = {
  state: "running" | "done" | "failed";
  phase: "release" | "amd" | "done";
  done: number;
  total: number;
  version: string | null;
  error: string | null;
};

export type Fsr4Status = {
  version: string | null;
  unpacked: boolean;
  dll_ready: boolean;
  ready: boolean;
  gpu: Fsr4Gpu | null;
  recipe: { driver: string; fsr: string; dll_size: number } | null;
  eula_url: string;
  games: string[];
  job: Fsr4Job | null;
};

export type Fsr4Result = {
  ok: boolean;
  error?: string;
  launch_options?: string | null;
};

export type Fsr4Game = {
  ok: boolean;
  error?: string;
  unpacked?: boolean;
  ready?: boolean;
  found?: boolean;
  ffx_dll?: string | null;
  anticheat?: boolean;
  ffx_by_amd?: boolean | null; // false: FidelityFX DLL not signed by AMD, FSR 4 probably fails (FSR4 Injector 1.3.0+)
  enabled?: boolean;
  verdict?: "ok" | "unused" | "failed" | "unknown" | null;
  reason?: string | null;
  watermark?: boolean;
  gpu_supported?: boolean;
};

export const fsr4Status = callable<[], Fsr4Status>("fsr4_status");
export const fsr4Install = callable<[], { ok: boolean; error?: string }>(
  "fsr4_install",
);
export const fsr4Remove = callable<[], { ok: boolean; error?: string }>(
  "fsr4_remove",
);
export const fsr4Games = callable<[], string[]>("fsr4_games");

export type Fsr4Details = {
  ok: boolean;
  error?: string;
  unpacked?: boolean;
  version?: string | null;
  logic_version?: string | null; // the release whose install steps are used (1.4.0 from FSR4 Injector 2.0 on)
  folder?: string;
  gpu?:
    | (Fsr4Gpu & { pci?: string; family?: number; rev?: number })
    | null;
  amd?: {
    driver: string;
    fsr: string;
    file_version: string;
    size_mb: number;
    ready: boolean;
    path: string;
  };
  launch_options?: { plain: string; watermark: string };
  games?: {
    appid: string;
    name: string;
    target_dir: string;
    verdict: string;
    reason: string;
    watermark: boolean;
  }[];
};
export const fsr4Details = callable<[], Fsr4Details>("fsr4_details");
export const fsr4CompatibleGames = callable<
  [],
  {
    ok: boolean;
    error?: string;
    games: {
      appid: string;
      name: string;
      ffx_dll: string;
      anticheat: boolean;
      ffx_by_amd?: boolean | null;
      enabled: boolean;
    }[];
  }
>("fsr4_compatible_games");
export const fsr4GameStatus = callable<[appid: string], Fsr4Game>(
  "fsr4_game_status",
);
export const fsr4GameOn = callable<
  [appid: string, current_launch_options: string],
  Fsr4Result
>("fsr4_game_on");
export const fsr4GameOff = callable<
  [appid: string, current_launch_options: string],
  Fsr4Result
>("fsr4_game_off");
export const fsr4Watermark = callable<
  [appid: string, on: boolean, current_launch_options: string],
  Fsr4Result & { watermark?: boolean }
>("fsr4_watermark");

// --- updates ---

export type PartUpdate = {
  error?: string;
  installed?: string | null;
  available?: string | null;
  update_available?: boolean;
  latest?: string | null; // newest upstream release (OptiScaler, MAKO)
  newer_upstream?: boolean;
};
export type Updates = {
  plugin: {
    error?: string;
    current?: string;
    latest?: string | null;
    update_available?: boolean;
    test_builds?: boolean;
    url?: string | null;
    sha256?: string | null;
  };
  optiscaler: PartUpdate;
  helixsr: PartUpdate;
  mako: PartUpdate;
  fsr4injector?: PartUpdate;
  anrfg?: PartUpdate;
};
export const checkUpdates = callable<[], Updates>("check_updates");
export const getTestBuilds = callable<[], boolean>("get_test_builds");
export const setTestBuilds = callable<[on: boolean], boolean>("set_test_builds");
export const getHideOptiSplash = callable<[], boolean>("get_hide_opti_splash");
export const setHideOptiSplash = callable<[on: boolean], { ok: boolean; on: boolean; games: number }>(
  "set_hide_opti_splash",
);
export const getSetupDone = callable<[], boolean>("get_setup_done");
export const setSetupDone = callable<[done: boolean], boolean>("set_setup_done");

// --- ANR FG (Apex Neural Rendering) ---

export type AnrJob = {
  state: "running" | "done" | "failed";
  done: number;
  total: number;
  version: string | null;
  error: string | null;
  refreshed?: number;
};

export type AnrStatus = {
  version: string | null;
  ready: boolean;
  built_at: string | null;
  games: string[];
  job: AnrJob | null;
};

export type AnrGame = {
  ok: boolean;
  error?: string;
  ready?: boolean;
  enabled?: boolean;
  target_dir?: string | null;
  launch_option?: string | null;
  model_size?: string | null;
  log?: string | null;
};

export type AnrResult = {
  ok: boolean;
  error?: string;
  launch_options?: string | null;
};

export const anrStatus = callable<[], AnrStatus>("anr_status");
export const anrInstall = callable<[], { ok: boolean; error?: string }>("anr_install");
export const anrRemove = callable<[], { ok: boolean; error?: string }>("anr_remove");
export const anrGames = callable<[], string[]>("anr_games");
export const anrGameStatus = callable<[appid: string], AnrGame>("anr_game_status");
export const anrGameOn = callable<[appid: string, current_launch_options: string], AnrResult>("anr_game_on");
export const anrGameOff = callable<[appid: string, current_launch_options: string], AnrResult>("anr_game_off");
export const anrModelSize = callable<
  [appid: string, size: string],
  { ok: boolean; error?: string; model_size?: string | null }
>("anr_model_size");

// Average output FPS (frames on screen, generated ones included), kept only in the plugin: see py_modules/multifg/fps.py
export type FpsSummary = {
  appid: string;
  choice: GameChoice;
  fg: string; // frame generation it ran with, e.g. "MAKO 2x"; "" when none is known
  avg_fps: number | null;
  avg_ms?: number | null; // average frame time (1000 / avg_fps); missing in results saved before 1.18.3
  low1_ms?: number | null; // 99th percentile frame time: the slowest 1% of frames take at least this
  low1_fps?: number | null; // 1000 / low1_ms
  counted_s: number;
  ignored_s: number;
  warmup_s: number;
  stalled_s: number;
  menus_s: number;
  qam_s?: number; // Quick Access Menu open (frame generation pauses then)
  top_fps: number | null;
  menus_left_out: boolean;
  menu_fps?: number | null; // average FPS of what was left out as menus
  timeline?: [number, number, number][]; // [seconds in, FPS, 1 when mostly menus] every 30 s
  started: number;
  length_s: number;
};
export type FpsStatus = {
  device: string;
  status: "idle" | "measuring" | "waiting" | "menu" | "unavailable";
  error: string;
  live: FpsSummary | null;
  saved: Record<string, FpsSummary>; // by Use choice, plus "|<frame gen>"
  capture: boolean; // the "Measure FPS" switch
  ingame_fg: string;
  ingame_fg_options: string[];
  ingame_detected: IngameDetected | null;
};
// The game's own frame gen found in its settings files: a guess ("XeSS FG 2x", "Off", "" for unclear) and the keys
export type IngameDetected = { guess: string; hits: { file: string; key: string; value: string; info?: boolean }[] };
export const detectIngameFg = callable<[appid: string], IngameDetected>("detect_ingame_fg");
export const fpsMenu = callable<[open: boolean], void>("fps_menu");
export const fpsWatch = callable<[appid: string], void>("fps_watch");
export const fpsStatus = callable<[appid: string], FpsStatus>("fps_status");
export const setIngameFg = callable<[appid: string, value: string], string>("set_ingame_fg");
export const setFpsCapture = callable<[on: boolean, running_appid: string], boolean>("set_fps_capture");

// anonymous install count (py_modules/multifg/telemetry.py)
export type InstallPing = { install_id: string; version: string; channel: string; device: string; os: string };
export type InstallCountStatus = { enabled: boolean; notice_seen: boolean; last_ping: InstallPing | null };
export const getInstallCount = callable<[], InstallCountStatus>("get_install_count");
export const setInstallCount = callable<[on: boolean], InstallCountStatus>("set_install_count");
export const setInstallNoticeSeen = callable<[], void>("set_install_notice_seen");

// FPS sharing and community FPS (py_modules/multifg/telemetry.py), both off unless switched on
export type FpsSharing = { share: boolean; community: boolean };
export type CommunityResult = {
  choice: GameChoice;
  fg: string;
  device: string;
  count: number;
  avg: number;
  low1?: number; // average 1% low FPS, once at least 3 shared results have one (1.18.3 and later)
  low_count?: number;
};
export type CommunityFps = { results: CommunityResult[]; error: string; off?: boolean; needs_share?: boolean };
export const getFpsSharing = callable<[], FpsSharing>("get_fps_sharing");
export const setFpsShare = callable<[on: boolean], FpsSharing>("set_fps_share");
export const setFpsCommunity = callable<[on: boolean], FpsSharing>("set_fps_community");
export const fpsCommunity = callable<[appid: string], CommunityFps>("fps_community");

// Load ReShade (multifg.reshade): OptiScaler loads ReShade64.dll in games with an OptiScaler from the plugin
export type ReShadeStatus = {
  ok: boolean;
  error?: string;
  available?: boolean; // the game has an OptiScaler (OptiScaler, HelixSR Scaler or ANR FG) to load it
  wanted?: boolean;
  on?: boolean;
  own_dll?: boolean; // a ReShade64.dll the plugin didn't put there is used
  blocked?: string | null;
  downloaded?: boolean;
  version?: string;
};
export const reshadeStatus = callable<[appid: string], ReShadeStatus>("reshade_status");
export const setReshade = callable<[appid: string, on: boolean], { ok: boolean; error?: string; on?: boolean; games?: number }>(
  "set_reshade",
);
