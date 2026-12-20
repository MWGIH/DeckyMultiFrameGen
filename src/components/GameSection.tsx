import { useEffect, useRef, useState } from "react";
import { ButtonItem, ConfirmModal, Field, PanelSection, PanelSectionRow, showModal, ToggleField } from "@decky/ui";
import { BelowDropdown, openPicker } from "./BelowDropdown";
import { ProgressRow } from "./ProgressRow";
import { FpsLine } from "./FpsLine";
import { GAME_NOTES } from "../gameNotes";
import { toaster, useQuickAccessVisible } from "@decky/api";
import {
  getGame,
  helixsrGameStatus,
  makoGameLaunchOptions,
  setGameBackend,
  type Backend,
  type GameChoice,
  type GameDetail,
  type GameSummary,
} from "../api";
import type { SelectedGame } from "../hooks/useSelectedGame";
import {
  hasLauncherSkip,
  LAUNCHER_SKIP_GAMES,
  launcherSkipOn,
  readLaunchOptions,
  setLauncherSkip,
  withLauncherSkip,
  writeLaunchOptions,
} from "../launchOptions";
import { MakoGame } from "./MakoGame";
import { gamePanelsAbout, hasGamePanels } from "./GamePanels";
import { openSettings } from "../settingsPage";
import { useShowAll } from "../showAll";
import { GameFolder } from "./GameFolder";
import { defaultProxyDll } from "../optiscalerOptions";
import {
  getInstallState,
  INSTALL_NAMES,
  installBackends,
  type InstallId,
  type InstallRefresh,
} from "../installs";
import { askHelixBuild, INSTALL_ABOUT } from "./FirstRunSetup";

const CHOICE_LABELS: Record<GameChoice, string> = {
  none: "Off",
  optiscaler: "OptiScaler",
  helixsr: "HelixSR",
  mako: "MAKO",
  "optiscaler+mako": "OptiScaler + MAKO",
  "helixsr+mako": "HelixSR + MAKO",
  "optiscaler+helixsr": "OptiScaler + HelixSR",
  "optiscaler+helixsr+mako": "OptiScaler + HelixSR + MAKO",
  fsr4injector: "FSR4 Injector (FSR 3.1+ games)",
  "fsr4injector+mako": "FSR4 Injector + MAKO (FSR 3.1+ games)",
  anrfg: "ANR FG (DLSS frame generation games)",
  "anrfg+helixsr": "ANR FG + HelixSR (DLSS frame generation games)",
};

// The Use list's order (Martin's pick): Off, ANR FG, FSR4 Injector, then combined options, single methods last
const CHOICE_ORDER: GameChoice[] = [
  "none",
  "anrfg",
  "anrfg+helixsr",
  "fsr4injector",
  "helixsr+mako",
  "optiscaler+helixsr+mako",
  "optiscaler+helixsr",
  "optiscaler+mako",
  "fsr4injector+mako",
  "helixsr",
  "optiscaler",
  "mako",
];
const choiceRank = (c: GameChoice) => {
  const i = CHOICE_ORDER.indexOf(c);
  return i < 0 ? CHOICE_ORDER.length : i;
};

// One line above Use on what the game is set up with, split into upscaler and frame generation
const SETUP: Record<GameChoice, [string, string]> = {
  none: ["", ""],
  optiscaler: ["OptiScaler", "OptiScaler"],
  helixsr: ["HelixSR", "none"],
  mako: ["game's own", "MAKO"],
  "optiscaler+mako": ["OptiScaler", "MAKO"],
  "helixsr+mako": ["HelixSR", "MAKO"],
  "optiscaler+helixsr": ["HelixSR in OptiScaler", "OptiScaler"],
  "optiscaler+helixsr+mako": ["HelixSR in OptiScaler", "MAKO"],
  fsr4injector: ["FSR 4 (FSR4 Injector)", "game's own"],
  "fsr4injector+mako": ["FSR 4 (FSR4 Injector)", "MAKO"],
  anrfg: ["game's own", "ANR FG (only while DLSS FG is on in the game)"],
  "anrfg+helixsr": ["HLX FSR 4 in ANR FG's OptiScaler", "ANR FG (only while DLSS FG is on in the game)"],
};

// a Use choice's name without its note, e.g. "FSR4 Injector + MAKO"
export const choiceLabel = (c: GameChoice) => CHOICE_LABELS[c].replace(/ \(.*\)$/, "");

function setupSummary(choice: GameChoice, running: boolean): string {
  const [up, fg] = SETUP[choice] ?? ["", ""];
  const line =
    choice === "none"
      ? "Currently set: Off"
      : `Currently set: ${up} upscaler, ${fg === "none" ? "no" : fg} frame gen`;
  return running ? `${line} · Running` : line;
}

const parts = (choice: GameChoice | null | undefined) =>
  choice ? choice.split("+") : [];

const toast = (body: string) => toaster.toast({ title: "MultiFrameGen", body });

// Under Use: what the game ships, and which choices that leaves out
function useDescription(detail: GameDetail, showAll: boolean): string | undefined {
  if (detail.upscalers == null) return undefined;
  const found = detail.upscalers.length
    ? `Found in the game: ${detail.upscalers.join(", ")}.`
    : "No FSR, DLSS or XeSS files found in the game.";
  const hidden = (detail.hidden ?? []).filter((h) => !h.choice.endsWith("+mako"));
  if (showAll) return `${found} Showing all options (Debug).`;
  if (!hidden.length) return found;
  const left = hidden
    .map(
      (h) =>
        `${CHOICE_LABELS[h.choice].replace(/ \(.*\)$/, "")} (${h.reason ?? `needs ${h.needs.join(" or ")}`})`,
    )
    .join(", ");
  return `${found} Not offered: ${left}.`;
}

const SOURCE_LABELS = {
  running: "Running now",
  library: "Open in your library",
  picked: "Picked from the list",
};

type Props = {
  selected: SelectedGame;
  games: GameSummary[];
  backends: Backend[] | null;
  onPick: (appid: string) => void;
  onChoice: (choice: GameChoice | null) => void;
  refresh: InstallRefresh;
};

export function GameSection({
  selected,
  games,
  backends,
  onPick,
  onChoice,
  refresh,
}: Props) {
  const [detail, setDetail] = useState<GameDetail | null>(null);
  const [reload, setReload] = useState(0); // bumped after a non-Steam game's folder changes

  useEffect(() => {
    setDetail(null);
    setReload(0);
  }, [selected?.appid]);
  useEffect(() => {
    let cancelled = false;
    if (selected) {
      getGame(selected.appid).then((d) => {
        if (!cancelled) setDetail(d);
      });
    }
    return () => {
      cancelled = true;
    };
  }, [selected?.appid, reload]);
  useEffect(
    () =>
      onChoice(
        detail?.ok && detail.installed ? (detail.backend ?? null) : null,
      ),
    [detail],
  );

  // --launcher-skip in the launch options of games with their own launcher, as soon as the game is shown
  const [skipLauncher, setSkipLauncher] = useState(false);
  const skipGame = Boolean(selected && selected.appid in LAUNCHER_SKIP_GAMES);
  useEffect(() => {
    if (!selected || !skipGame || !detail?.ok || !detail.installed) return;
    const id = Number(selected.appid);
    const on = launcherSkipOn(selected.appid);
    setSkipLauncher(on);
    readLaunchOptions(id).then((current) => {
      if (current !== null && hasLauncherSkip(current) !== on)
        writeLaunchOptions(id, withLauncherSkip(current, on));
    });
  }, [selected?.appid, detail?.ok, detail?.installed]);
  const toggleSkipLauncher = async (on: boolean) => {
    if (!selected) return;
    const id = Number(selected.appid);
    setLauncherSkip(selected.appid, on);
    setSkipLauncher(on);
    const current = await readLaunchOptions(id);
    if (current === null || !writeLaunchOptions(id, withLauncherSkip(current, on)))
      toast(
        `Couldn't change the launch options. ${on ? "Add" : "Remove"} --launcher-skip in Steam.`,
      );
  };

  const [showAll] = useShowAll();
  // The choice being patched in (or "none" while a method is taken out); null when nothing is running
  const [switching, setSwitching] = useState<GameChoice | null>(null);
  // Switching swaps DLLs and launch options the running game already loaded, so it waits until the game is closed
  const gameRunning = selected?.source === "running";

  // MAKO only runs from the launch options: one left there while Use has no MAKO (e.g. Use set to Off while the game
  // was uninstalled, then the game reinstalled) is taken out as soon as the game is shown
  useEffect(() => {
    if (!selected || !detail?.ok || switching !== null || gameRunning) return;
    if (parts(detail.backend ?? "none").includes("mako")) return;
    const id = Number(selected.appid);
    const gameName = detail.name ?? selected.name ?? "the game";
    let cancelled = false;
    readLaunchOptions(id).then(async (current) => {
      if (cancelled || current === null || !/mako-(?:run|launch)/.test(current)) return;
      const r = await makoGameLaunchOptions(current, false);
      if (cancelled || !r.ok || r.launch_options === undefined || r.launch_options === current) return;
      toast(
        writeLaunchOptions(id, r.launch_options)
          ? `MAKO was still in ${gameName}'s launch options, so it was taken out (Use isn't set to MAKO).`
          : `MAKO is still in ${gameName}'s launch options. Remove it in Steam: ${r.launch_options || "(empty)"}`,
      );
    });
    return () => {
      cancelled = true;
    };
  }, [selected?.appid, detail?.ok, detail?.backend, switching, gameRunning]);
  // A game whose launcher MAKO has to stay out of (XIVLauncher for FINAL FANTASY XIV) set to MAKO before the plugin
  // did that: its launch options get the setting that keeps MAKO in the game only
  useEffect(() => {
    if (!selected || !detail?.ok || switching !== null || gameRunning) return;
    if (!parts(detail.backend ?? "none").includes("mako")) return;
    const id = Number(selected.appid);
    let cancelled = false;
    readLaunchOptions(id).then(async (current) => {
      if (cancelled || current === null || !/mako-(?:run|launch)/.test(current) || current.includes("MAKO_PROFILE="))
        return;
      const r = await makoGameLaunchOptions(current, true, selected.appid);
      if (cancelled || !r.ok || !r.game_only || r.launch_options === undefined || r.launch_options === current) return;
      toast(
        writeLaunchOptions(id, r.launch_options)
          ? "MAKO now stays out of the game's launcher and only runs in the game."
          : `Set the game's launch options in Steam to: ${r.launch_options}`,
      );
    });
    return () => {
      cancelled = true;
    };
  }, [selected?.appid, detail?.ok, detail?.backend, switching, gameRunning]);
  // HelixSR / HelixSR + MAKO chosen but HelixSR not in the game: choosing doesn't put it in a game with anti-cheat
  // (or it failed), so a note under Use says so until it's installed from Game options
  const visible = useQuickAccessVisible();
  const [helixMissing, setHelixMissing] = useState<{ anticheat: string[] } | null>(null);
  const helixAlone = detail?.backend === "helixsr" || detail?.backend === "helixsr+mako";
  const helixReady = Boolean(backends?.find((b) => b.id === "helixsr")?.installed);
  useEffect(() => {
    setHelixMissing(null);
    if (!selected || !detail?.ok || !detail.installed || !helixAlone || !helixReady || switching !== null || !visible)
      return;
    let cancelled = false;
    helixsrGameStatus(selected.appid)
      .then((g) => {
        if (!cancelled && g.ok && g.found && !g.installed) setHelixMissing({ anticheat: g.anticheat ?? [] });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selected?.appid, detail?.ok, detail?.installed, detail?.backend, helixReady, switching, visible]);

  // Switching takes the previous choice out of the game (OptiScaler and HelixSR can't both be in it)
  const choose = async (choice: GameChoice) => {
    if (!selected || choice === detail?.backend) return;
    if (gameRunning) {
      toast("Close the game before changing Use.");
      return;
    }
    const id = Number(selected.appid);
    const gameName = detail?.name ?? selected.name ?? "the game";
    setSwitching(choice);
    // One toast per change, once it's done: the panel shows the progress meanwhile
    try {
      // Steam keeps a game's launch options while it's uninstalled, so MAKO's launcher is taken out (or put in) then too
      const current = await readLaunchOptions(id);
      const r = await setGameBackend(
        selected.appid,
        choice,
        current,
        defaultProxyDll(selected.appid),
      );
      if (r.ok) {
        setDetail((d) => (d ? { ...d, backend: choice } : d));
        const problems: string[] = [];
        const hints: string[] = [];
        if (
          r.launch_options != null &&
          !writeLaunchOptions(id, r.launch_options)
        )
          problems.push(
            `Couldn't update the launch options. Set them in Steam: ${r.launch_options || "(empty)"}`,
          );
        if (r.opti) {
          if (r.opti.ok) hints.push("Select DLSS in the game to get FSR / XeSS; Insert opens OptiScaler's menu.");
          else problems.push(`OptiScaler wasn't patched in: ${r.opti.error}`);
        }
        if (r.fsr4) {
          if (r.fsr4.ok) hints.push("Choose AMD FSR as the game's upscaler.");
          else problems.push(`FSR4 Injector wasn't put in: ${r.fsr4.error}`);
        }
        if (r.anr) {
          if (r.anr.ok)
            hints.push(
              choice === "anrfg+helixsr"
                ? "Pick DLSS upscaling and DLSS frame generation in the game: HLX FSR 4 upscales, ANR FG makes the frames."
                : "Turn on DLSS frame generation in the game.",
            );
          else problems.push(`ANR FG wasn't put in: ${r.anr.error}`);
        }
        if (r.helix) {
          if (r.helix.skipped === "anticheat") problems.push(`HelixSR isn't in it yet: ${r.helix.error}`);
          else if (!r.helix.ok) problems.push(`HelixSR wasn't put in: ${r.helix.error}`);
          else if (r.helix.route === "scaler")
            hints.push("Select DLSS in the game (or FSR / XeSS without DLSS); Insert opens HelixSR's menu.");
          else hints.push("Select AMD FSR as the game's upscaler.");
        }
        if (r.helix_in_opti && !r.helix_in_opti.ok)
          problems.push(`HelixSR wasn't added to OptiScaler: ${r.helix_in_opti.error}`);
        const what =
          choice === "none"
            ? `${CHOICE_LABELS[detail?.backend ?? "none"].replace(/ \(.*\)$/, "")} removed from ${gameName}.`
            : `${gameName} is set to ${CHOICE_LABELS[choice].replace(/ \(.*\)$/, "")}.`;
        toast(
          problems.length
            ? `${what} ${problems.join(" ")}`
            : `${what} You can start the game now.${hints.length ? " " + hints.join(" ") : ""}`,
        );
      } else {
        toast(r.message ?? "Couldn't save the choice");
      }
    } finally {
      setSwitching(null);
    }
  };

  const installed = new Set(
    (backends ?? []).filter((b) => b.installed).map((b) => b.id as string),
  );
  // the backends a choice needs that aren't installed (none until the backend list has loaded)
  const missingFor = (c: GameChoice): InstallId[] =>
    backends ? (parts(c).filter((id) => id !== "none" && !installed.has(id)) as InstallId[]) : [];

  // A Use choice whose backends aren't installed: they're installed first, then the game is set to it
  const [installingFor, setInstallingFor] = useState<{ appid: string; choice: GameChoice } | null>(null);
  const chooseRef = useRef(choose);
  chooseRef.current = choose;
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const installThenChoose = (c: GameChoice, missing: InstallId[]) => {
    if (!selected) return;
    const appid = selected.appid;
    const gameName = detail?.name ?? selected.name ?? "the game";
    const label = CHOICE_LABELS[c].replace(/ \(.*\)$/, "");
    const names = missing.map((id) => INSTALL_NAMES[id]);
    const what = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
    const notes = missing.map((id) => `${INSTALL_NAMES[id]}: ${INSTALL_ABOUT[id].about}`).join("\n");
    showModal(
      <ConfirmModal
        strTitle={`Install ${what}?`}
        strDescription={
          <div style={{ whiteSpace: "pre-line" }}>
            {`${label} needs ${what}, which ${names.length > 1 ? "aren't" : "isn't"} installed yet. Install ` +
          `${names.length > 1 ? "them" : "it"} now? ${gameName} is set to ${label} once ${names.length > 1 ? "they're" : "it's"} done.\n\n${notes}` +
          (missing.includes("helixsr") ? "\n\nYou're asked next whether to build HelixSR." : "")}
          </div>
        }
        strOKButtonText="Install"
        onOK={() => {
          const s = getInstallState();
          if (s.batch || s.starting) {
            toast("Wait for the installs or updates going on to finish, then pick again.");
            return;
          }
          askHelixBuild(missing, (build) => start(build));
        }}
      />,
    );
    const start = (build: boolean | undefined) => {
          setInstallingFor({ appid, choice: c });
          installBackends(missing, {
            helixBuild: build,
            refresh,
            after: (failed) => {
              setInstallingFor(null);
              if (failed.length) return; // the install's own toast says what went wrong
              if (selectedRef.current?.appid !== appid)
                toast(`${what} ${names.length > 1 ? "are" : "is"} installed: open ${gameName} and pick ${label} again.`);
              else chooseRef.current(c);
            },
          }).catch((e) => {
            setInstallingFor(null);
            toast(`Couldn't install ${what}: ${e}`);
          });
    };
  };
  const installingHere = installingFor && installingFor.appid === selected?.appid ? installingFor : null;
  const name =
    detail?.name ?? selected?.name ?? (selected ? `App ${selected.appid}` : "");

  // The Use button with its warning and progress rows: under the average FPS, above the other FPS rows
  const useRows = (
    <>
    {detail?.ok && gameRunning && (
      <PanelSectionRow>
        <Field
          label="⚠️ Close the game to change the option"
          description="Changing it while the game runs swaps files the game has open and can crash it, and new launch options only apply on the next start. Exit the game, then pick again."
        />
      </PanelSectionRow>
    )}
    {detail?.ok && (detail.installed || !detail.non_steam || detail.backend !== "none") && (
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          description={useDescription(detail, showAll)}
          disabled={switching !== null || gameRunning || installingHere !== null}
          onClick={() =>
            openPicker(
              "Use",
              ((showAll ? detail.all_choices : null) ?? detail.choices ?? [])
                // every method the game can use: one that isn't installed yet is installed when it's picked
                .slice()
                .sort((a, b) => choiceRank(a) - choiceRank(b))
                .map((c) => ({
                  data: c,
                  label:
                    c !== detail.backend && missingFor(c).length
                      ? `${CHOICE_LABELS[c]} (not installed)`
                      : CHOICE_LABELS[c],
                })),
              detail.backend,
              (o) => {
                const c = o.data as GameChoice;
                const missing = c === detail.backend ? [] : missingFor(c);
                if (missing.length) installThenChoose(c, missing);
                else choose(c);
              },
            )
          }
        >
          {(detail.backend ?? "none") === "none" ? "Choose an option" : "Change option"}
        </ButtonItem>
      </PanelSectionRow>
    )}
    {helixMissing && switching === null && selected && (
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          label={
            helixMissing.anticheat.length
              ? `⚠️ HelixSR isn't in the game: it uses ${helixMissing.anticheat.join(", ")}`
              : "⚠️ HelixSR isn't in the game yet"
          }
          description={
            helixMissing.anticheat.length
              ? `Games with anti-cheat don't get HelixSR by itself: changing game files can get you banned online, and Easy Anti-Cheat stopped Gears of War: E-Day with HelixSR's FSR drop-in.${parts(detail?.backend).includes("mako") ? " MAKO is on." : ""} To use HelixSR anyway, press Install HelixSR in Game options. OptiScaler + HelixSR ran fine in Gears of War: E-Day.`
              : "Install it from Game options."
          }
          onClick={() => openSettings("game", selected.appid, name)}
        >
          Open Game options
        </ButtonItem>
      </PanelSectionRow>
    )}
    {installingHere && (
      <PanelSectionRow>
        <Field
          label={`Installing for ${CHOICE_LABELS[installingHere.choice].replace(/ \(.*\)$/, "")}…`}
          description="The game is set to it as soon as the install is done. Progress is at the top of the panel."
        />
      </PanelSectionRow>
    )}
    {switching !== null && (
      <ProgressRow
        title={
          switching === "none"
            ? "Removing from the game, please wait…"
            : `Patching ${CHOICE_LABELS[switching].replace(/ \(.*\)$/, "")}, please wait…`
        }
        detail="Don't start the game until this is done."
      />
    )}
    </>
  );

  return (
    <PanelSection title="Game">
      {(!selected || selected.source === "picked") && (
        <PanelSectionRow>
          <BelowDropdown
            label="Choose a game"
            description="No game is running or open in your library"
            menuLabel="Installed games"
            strDefaultLabel="Pick a game"
            rgOptions={games.map((g) => ({
              data: g.appid,
              label: g.non_steam ? `${g.name} (non-Steam)` : g.name,
            }))}
            selectedOption={
              selected?.source === "picked" ? selected.appid : undefined
            }
            onChange={(o) => onPick(String(o.data))}
          />
        </PanelSectionRow>
      )}
      {selected && (
        <>
          <PanelSectionRow>
            <Field
              label={name}
              description={`${SOURCE_LABELS[selected.source]}${detail?.non_steam ? " · Non-Steam game" : ""}`}
            >
              {detail && !detail.installed ? (detail.non_steam ? "Folder needed" : "Not installed") : null}
            </Field>
          </PanelSectionRow>
          {detail?.ok && detail.non_steam && (
            <GameFolder
              appid={selected.appid}
              detail={detail}
              locked={gameRunning || switching !== null}
              onChanged={() => setReload((n) => n + 1)}
            />
          )}
          {detail?.ok && (GAME_NOTES[selected.appid] ?? GAME_NOTES[detail.notes_key ?? ""]) && (
            <PanelSectionRow>
              <Field
                label="Tested with this game"
                description={GAME_NOTES[selected.appid] ?? GAME_NOTES[detail.notes_key ?? ""]}
              />
            </PanelSectionRow>
          )}
          {detail?.ok && detail.installed && skipGame && (
            <PanelSectionRow>
              <ToggleField
                label="Skip the game's launcher"
                description="Adds --launcher-skip to the launch options so the game starts straight away. Turn it off if you need the launcher, e.g. to change its settings or mods."
                checked={skipLauncher}
                onChange={toggleSkipLauncher}
              />
            </PanelSectionRow>
          )}
          {detail?.ok && (detail.installed || !detail.non_steam || detail.backend !== "none") && (
            <PanelSectionRow>
              <Field
                label={switching !== null ? "Changing the setup…" : setupSummary(detail.backend ?? "none", gameRunning)}
                bottomSeparator="none"
              />
            </PanelSectionRow>
          )}
          {detail?.ok && (detail.installed || !detail.non_steam || detail.backend !== "none") ? (
            <FpsLine
              appid={selected.appid}
              choice={detail.backend ?? "none"}
              running={gameRunning}
              label={(c) => CHOICE_LABELS[c].replace(/ \(.*\)$/, "")}
              hidden={switching !== null}
            >
              {useRows}
            </FpsLine>
          ) : (
            useRows
          )}
          {detail?.ok && detail.installed && (
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                description={`Frame gen set in the game${hasGamePanels(detail.backend) ? `; ${gamePanelsAbout(detail.backend)}` : "."} On the settings page.`}
                onClick={() => openSettings("game", selected.appid, name)}
              >
                Game options
              </ButtonItem>
            </PanelSectionRow>
          )}
          {detail?.ok &&
            detail.installed &&
            parts(detail.backend).includes("mako") && (
              <MakoGame
                appid={selected.appid}
                makoInstalled={installed.has("mako")}
              />
            )}
        </>
      )}
    </PanelSection>
  );
}
