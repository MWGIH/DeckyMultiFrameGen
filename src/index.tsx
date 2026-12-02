import { useEffect, useRef, useState } from "react";
import {
  PanelSection,
  ToggleField,
  PanelSectionRow,
  staticClasses,
} from "@decky/ui";
import { addEventListener, definePlugin, removeEventListener, toaster, useQuickAccessVisible } from "@decky/api";
import { LuGalleryHorizontalEnd } from "react-icons/lu";
import {
  fpsMenu,
  getBackends,
  listInstalledGames,
  logError,
  type Backend,
  type GameSummary,
} from "./api";
import { useSelectedGame } from "./hooks/useSelectedGame";
import { BackendsHeader, BackendsSection, useBackendsCollapsed } from "./components/BackendsSection";
import { GameSection } from "./components/GameSection";
import { DebugSection } from "./components/DebugSection";
import { InstallCountNotice } from "./components/InstallCount";
import { useHelixStatus } from "./components/HelixSRSetup";
import { useOptiStatus } from "./components/OptiScaler";
import { useFsr4Status } from "./components/FSR4Injector";
import { useAnrStatus } from "./components/ANRFG";
import {
  fsr4Status,
  anrStatus,
  helixsrStatus,
  optiscalerStatus,
  type GameChoice,
} from "./api";
import { Content as MakoContent } from "./mako/components/Content";
import { startDailyUpdateCheck } from "./dailyUpdateCheck";
import { startFpsWatch } from "./fpsWatch";
import { PLUGIN_NAME, reopenAfterUpdate } from "./reopenAfterUpdate";
import { useTouchScroll } from "./touchScroll";

const PICKED_KEY = "multifg:picked";
const MAKO_HIDDEN_KEY = "multifg:makoHidden";
const MAKO_FULL_KEY = "multifg:makoFull";

// A boolean kept in localStorage, so the panel opens the way it was left
function usePersisted(key: string, initial: boolean) {
  const [value, setValue] = useState(() => {
    try {
      const saved = localStorage.getItem(key);
      return saved === null ? initial : saved === "1";
    } catch {
      return initial;
    }
  });
  const set = (next: boolean) => {
    setValue(next);
    try {
      localStorage.setItem(key, next ? "1" : "0");
    } catch {
      // just not remembered
    }
  };
  return [value, set] as const;
}
const BACKEND_POLL_MS = 5000;

function readPicked(): string | null {
  try {
    return localStorage.getItem(PICKED_KEY);
  } catch {
    return null;
  }
}

function Content() {
  const [backends, setBackends] = useState<Backend[] | null>(null);
  const [games, setGames] = useState<GameSummary[]>([]);
  const [picked, setPicked] = useState<string | null>(readPicked);
  const selected = useSelectedGame(picked);
  // The panel stays mounted (alwaysRender) while the Quick Access Menu is closed; what polls only runs while it's open
  const visible = useQuickAccessVisible();
  // frame generation pauses while the menu is open, so FPS isn't sampled then
  // (said again every few seconds while open: the plugin counts it closed once that stops, so a missed "closed"
  // can't leave FPS unmeasured)
  useEffect(() => {
    fpsMenu(visible).catch(() => {});
    if (!visible) return;
    const id = setInterval(() => fpsMenu(true).catch(() => {}), 3000);
    return () => {
      clearInterval(id);
      fpsMenu(false).catch(() => {});
    };
  }, [visible]);
  const touchRef = useTouchScroll<HTMLDivElement>();
  const [backendsCollapsed, toggleBackends] = useBackendsCollapsed();
  const [helix, setHelix] = useHelixStatus();
  const refreshHelix = () => helixsrStatus().then(setHelix);
  const [opti, setOpti] = useOptiStatus();
  const [fsr4, setFsr4] = useFsr4Status();
  const [anr, setAnr] = useAnrStatus();
  const refreshAnr = () => {
    anrStatus().then(setAnr);
    refreshBackends();
  };
  const refreshFsr4 = () => {
    fsr4Status().then(setFsr4);
    refreshBackends();
  };
  const [choice, setChoice] = useState<GameChoice | null>(null);
  const makoGame = Boolean(choice?.split("+").includes("mako"));
  // MAKO's controls: shown for a MAKO game unless hidden; light or full
  const [makoHidden, setMakoHidden] = usePersisted(MAKO_HIDDEN_KEY, false);
  const [makoFull, setMakoFull] = usePersisted(MAKO_FULL_KEY, false);
  const makoShown = makoGame && !makoHidden;
  const toggleMako = () => setMakoHidden(!makoHidden);
  // once MAKO is first installed (from Backends or its own panel), its settings open in the light view
  const makoInstalled = backends?.find((b) => b.id === "mako")?.installed;
  const makoWasInstalled = useRef<boolean | undefined>(undefined);
  useEffect(() => {
    if (makoWasInstalled.current === false && makoInstalled) {
      setMakoFull(false);
      setMakoHidden(false);
    }
    if (makoInstalled !== undefined) makoWasInstalled.current = makoInstalled;
  }, [makoInstalled]);
  const refreshOpti = () => optiscalerStatus().then(setOpti);
  const refreshAll = {
    opti: refreshOpti,
    helix: refreshHelix,
    mako: () => refreshBackends(),
    fsr4: refreshFsr4,
    anr: refreshAnr,
  };

  const refreshBackends = () =>
    getBackends()
      .then(setBackends)
      .catch((e) => logError(`get_backends: ${e}`));
  useEffect(() => {
    listInstalledGames()
      .then((r) => setGames(r.games))
      .catch((e) => logError(`list_installed_games: ${e}`));
  }, []);
  useEffect(() => {
    if (!visible) return;
    refreshBackends();
    const id = setInterval(refreshBackends, BACKEND_POLL_MS);
    return () => clearInterval(id);
  }, [visible]);

  const pick = (appid: string) => {
    setPicked(appid);
    try {
      localStorage.setItem(PICKED_KEY, appid);
    } catch {
      // the pick just isn't remembered
    }
  };

  return (
    // touch-action: none, so a swipe is scrolled once, by useTouchScroll
    <div ref={touchRef} style={{ touchAction: "none" }}>
      <InstallCountNotice />
      <BackendsHeader
        backends={backends}
        helix={helix}
        collapsed={backendsCollapsed}
        onToggle={toggleBackends}
        jobs={{ opti: opti?.job, helix: helix?.job, fsr4: fsr4?.job, anr: anr?.job }}
        onUpdated={{
          opti: refreshOpti,
          helix: refreshHelix,
          mako: refreshBackends,
          fsr4: refreshFsr4,
          anr: refreshAnr,
        }}
      />
      <GameSection
        selected={selected}
        games={games}
        backends={backends}
        helix={helix}
        opti={opti}
        fsr4={fsr4}
        anr={anr}
        onPick={pick}
        onChoice={setChoice}
        refresh={refreshAll}
      />
      {/* MAKO Decky's own controls (vendored, GPL-3.0) for a MAKO game, with ours to switch view or hide below */}
      {/* only while the menu is open: its live status polls MAKO's Renderer every few seconds */}
      {makoShown && visible && <MakoContent variant={makoFull ? "full" : "light"} />}
      {makoGame && (
        <PanelSection title={makoShown ? undefined : "MAKO"}>
          {makoShown && (
            <PanelSectionRow>
              <ToggleField
                label="Show all MAKO settings"
                checked={makoFull}
                onChange={setMakoFull}
              />
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <ToggleField
              label="Show MAKO settings"
              checked={makoShown}
              onChange={toggleMako}
            />
          </PanelSectionRow>
        </PanelSection>
      )}
      {/* installs, updates and setup: needed rarely, so below the game */}
      {!backendsCollapsed && (
        <BackendsSection
            backends={backends}
            helix={helix}
            onHelixChange={refreshHelix}
            opti={opti}
            onOptiChange={refreshOpti}
            onMakoChange={refreshBackends}
            fsr4={fsr4}
            onFsr4Change={refreshFsr4}
            anr={anr}
            onAnrChange={refreshAnr}
        />
      )}
      <DebugSection appid={selected?.appid ?? null} choice={choice} helix={helix} />
    </div>
  );
}

// the backend patched OptiScaler back into a game Steam had just updated (the update put the game's files over it)
const GAME_REPATCHED = "multifg_game_repatched";
const onGameRepatched = (name: string) =>
  toaster.toast({ title: "MultiFrameGen", body: `${name} was updated: OptiScaler is patched in again` });

export default definePlugin(() => {
  const stopUpdateCheck = startDailyUpdateCheck();
  const stopFpsWatch = startFpsWatch();
  const repatched = addEventListener<[string]>(GAME_REPATCHED, onGameRepatched);
  reopenAfterUpdate().catch(() => {});
  return {
    name: PLUGIN_NAME,
    titleView: <div className={staticClasses.Title}>MultiFrameGen</div>,
    alwaysRender: true,
    content: <Content />,
    icon: <LuGalleryHorizontalEnd />,
    onDismount: () => {
      stopUpdateCheck();
      stopFpsWatch();
      removeEventListener(GAME_REPATCHED, repatched);
    },
  };
});
