import { useEffect, useState } from "react";
import { Field, PanelSection, PanelSectionRow, Router, Tabs, ToggleField } from "@decky/ui";
import {
  getBackends,
  getGame,
  getHideOptiSplash,
  logError,
  setHideOptiSplash,
  type Backend,
  type GameDetail,
} from "../api";
import { BackendsSection } from "./BackendsSection";
import { DebugSection } from "./DebugSection";
import { GamePanels, hasGamePanels } from "./GamePanels";
import { FpsCompare, IngameFgPicker } from "./FpsLine";
import { choiceLabel } from "./GameSection";
import { useSharedStatus } from "../sharedStatus";
import { Content as MakoContent } from "../mako/components/Content";
import { settingsOpening, type SettingsTab } from "../settingsPage";

const BACKEND_POLL_MS = 5000;

// OptiScaler's "press Insert" message when a game starts: hidden by default (some games show it again and again
// while playing); one switch for every game
function OptiSplash() {
  const [hidden, setHidden] = useState<boolean | null>(null);
  useEffect(() => {
    getHideOptiSplash().then(setHidden, () => setHidden(true));
  }, []);
  if (hidden === null) return null;
  return (
    <PanelSection title="All games">
      <PanelSectionRow>
        <ToggleField
          label="Show OptiScaler's start-up message"
          description="The “press Insert for the menu” message in games with OptiScaler, ANR FG or HelixSR Scaler. Off by default: some games show it again and again while playing. Insert opens the menu either way."
          checked={!hidden}
          onChange={(show) => {
            setHidden(!show);
            setHideOptiSplash(!show).catch((e) => logError(`set_hide_opti_splash: ${e}`));
          }}
        />
      </PanelSectionRow>
    </PanelSection>
  );
}

const note = (label: string, description?: string) => (
  <PanelSection>
    <PanelSectionRow>
      <Field label={label} description={description} />
    </PanelSectionRow>
  </PanelSection>
);

// The full-screen settings page, opened from the Quick Access Menu's Settings, Game options and All MAKO settings
export function SettingsPage() {
  const [{ tab: firstTab, appid, name }] = useState(settingsOpening);
  const [tab, setTab] = useState<SettingsTab>(firstTab);
  const [backends, setBackends] = useState<Backend[] | null>(null);
  const [detail, setDetail] = useState<GameDetail | null>(null);
  const { helix, opti, fsr4, anr, refreshHelix, refreshOpti, refreshFsr4: fsr4Refresh, refreshAnr: anrRefresh } =
    useSharedStatus();
  const [optiChanged, setOptiChanged] = useState(0);

  const refreshBackends = () =>
    getBackends()
      .then(setBackends)
      .catch((e) => logError(`get_backends: ${e}`));
  useEffect(() => {
    refreshBackends();
    const id = setInterval(refreshBackends, BACKEND_POLL_MS);
    return () => clearInterval(id);
  }, []);
  useEffect(() => {
    if (appid) getGame(appid).then(setDetail);
  }, [appid]);

  const refreshFsr4 = () => {
    fsr4Refresh();
    refreshBackends();
  };
  const refreshAnr = () => {
    anrRefresh();
    refreshBackends();
  };

  const choice = detail?.ok && detail.installed ? (detail.backend ?? "none") : null;
  const running = !!appid && String(Router.MainRunningApp?.appid ?? "") === appid;
  const gameName = detail?.name ?? name ?? (appid ? `App ${appid}` : "");

  const gameTab = !appid
    ? note("No game selected", "Open a game in your library, or pick one in the Quick Access Menu, then open Game options.")
    : !detail
      ? note(gameName, "Loading…")
      : (
          <>
            <PanelSection title={gameName}>
              {running && choice && hasGamePanels(choice) && (
                <PanelSectionRow>
                  <Field
                    label="⚠️ The game is running"
                    description="Changes that swap the game's files wait until it's closed."
                  />
                </PanelSectionRow>
              )}
              <IngameFgPicker appid={appid} />
              {(!choice || !hasGamePanels(choice)) && (
                <PanelSectionRow>
                  <Field
                    label="No backend options"
                    description="The game isn't set to a method with options of its own. Change Use in the Quick Access Menu."
                  />
                </PanelSectionRow>
              )}
            </PanelSection>
            {choice && hasGamePanels(choice) && (
              <GamePanels
                appid={appid}
                choice={choice}
                running={running}
                helix={helix}
                opti={opti}
                fsr4={fsr4}
                anr={anr}
                autoPatch={!running}
                optiChanged={optiChanged}
                onOptiChange={() => setOptiChanged((n) => n + 1)}
              />
            )}
          </>
        );

  return (
    // below Steam's header bar, filling the rest of the screen
    <div style={{ marginTop: "40px", height: "calc(100% - 40px)", background: "#0005" }}>
      <Tabs
        activeTab={tab}
        onShowTab={(t: string) => setTab(t as SettingsTab)}
        autoFocusContents
        tabs={[
          {
            id: "game",
            title: "Game options",
            content: (
              <>
                {gameTab}
                <OptiSplash />
              </>
            ),
          },
          {
            id: "fps",
            title: "FPS results",
            content: appid ? (
              <FpsCompare appid={appid} choice={choice} label={choiceLabel} />
            ) : (
              note("No game selected", "Open a game in your library, or pick one in the Quick Access Menu.")
            ),
          },
          { id: "mako", title: "MAKO", content: <MakoContent variant="full" /> },
          {
            id: "backends",
            title: "Backends",
            content: (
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
            ),
          },
          {
            id: "debug",
            title: "Debug",
            content: <DebugSection appid={appid} choice={choice} helix={helix} alwaysShown />,
          },
        ]}
      />
    </div>
  );
}
