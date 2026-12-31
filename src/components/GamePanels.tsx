import type { AnrStatus, Fsr4Status, GameChoice, HelixStatus, OptiStatus } from "../api";
import { HelixSRGame } from "./HelixSRGame";
import { OptiScalerGame } from "./OptiScaler";
import { HelixInOptiGame } from "./HelixInOpti";
import { Fsr4Game } from "./FSR4Injector";
import { AnrGame } from "./ANRFG";
import { ReShadeSwitch } from "./ReShadeSwitch";

const parts = (choice: GameChoice | null | undefined) => (choice ? choice.split("+") : []);

// Whether a game set to this choice has backend options of its own (shown on the settings page's game tab)
export function hasGamePanels(choice: GameChoice | null | undefined): boolean {
  const p = parts(choice);
  return p.includes("optiscaler") || p.includes("helixsr") || p.includes("fsr4injector") || p.includes("anrfg");
}

// What the game options are, for the button that opens them
export function gamePanelsAbout(choice: GameChoice | null | undefined): string {
  const p = parts(choice);
  const what: string[] = [];
  if (p.includes("optiscaler")) what.push("OptiScaler's proxy DLL, FSR 4 files and frame generation");
  if (p.includes("helixsr") && !p.includes("anrfg"))
    what.push(p.includes("optiscaler") ? "HelixSR in OptiScaler" : "HelixSR's route and frame generation");
  if (p.includes("fsr4injector")) what.push("FSR4 Injector for this game");
  if (p.includes("anrfg")) what.push("ANR FG for this game");
  if (p.includes("optiscaler") || p.includes("helixsr") || p.includes("anrfg")) what.push("ReShade effects");
  return what.length ? `${what.join("; ")}.` : "";
}

type Props = {
  appid: string;
  choice: GameChoice;
  running: boolean;
  helix: HelixStatus | null;
  opti: OptiStatus | null;
  fsr4: Fsr4Status | null;
  anr: AnrStatus | null;
  autoPatch: boolean;
  optiChanged: number;
  onOptiChange: () => void;
};

// The options of the backends a game is set to: OptiScaler's proxy DLL and FSR 4 files, HelixSR's route, etc.
export function GamePanels({
  appid,
  choice,
  running,
  helix,
  opti,
  fsr4,
  anr,
  autoPatch,
  optiChanged,
  onOptiChange,
}: Props) {
  const p = parts(choice);
  return (
    <>
      {p.includes("helixsr") && !p.includes("optiscaler") && !p.includes("anrfg") && (
        <HelixSRGame appid={appid} helix={helix} />
      )}
      {p.includes("optiscaler") && (
        <OptiScalerGame
          appid={appid}
          status={opti}
          running={running}
          autoPatch={autoPatch}
          refresh={optiChanged}
          onChange={onOptiChange}
        />
      )}
      {p.includes("optiscaler") && p.includes("helixsr") && (
        <HelixInOptiGame appid={appid} helix={helix} refresh={optiChanged} />
      )}
      {p.includes("fsr4injector") && <Fsr4Game key={`${appid}:${choice}`} appid={appid} status={fsr4} />}
      {p.includes("anrfg") && <AnrGame key={appid} appid={appid} status={anr} />}
      {(p.includes("optiscaler") || p.includes("helixsr") || p.includes("anrfg")) && (
        <ReShadeSwitch key={`${appid}:${choice}`} appid={appid} refresh={optiChanged} />
      )}
    </>
  );
}
