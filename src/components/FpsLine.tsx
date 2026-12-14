import { useEffect, useState, type ReactNode } from "react";
import { ButtonItem, Field, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { useQuickAccessVisible } from "@decky/api";
import {
  detectIngameFg,
  fpsCommunity,
  fpsStatus,
  getFpsSharing,
  logError,
  setFpsCommunity,
  setFpsShare,
  type CommunityFps,
  type CommunityResult,
  type FpsSharing,
  setFpsCapture,
  setIngameFg,
  type FpsStatus,
  type FpsSummary,
  type GameChoice,
  type IngameDetected,
} from "../api";
import { BelowDropdown } from "./BelowDropdown";
import { InfoField } from "./InfoField";
import { openSettings } from "../settingsPage";

const POLL_MS = 5000;

function duration(s: number): string {
  if (s < 60) return `${Math.round(s)} s`;
  const min = Math.round(s / 60);
  if (min < 60) return `${min} min`;
  return `${Math.floor(min / 60)} h ${min % 60} min`;
}

// What was left out of the average and why, e.g. "3 min left out (start-up, menus at 90 FPS)"
function ignoredText(s: FpsSummary): string {
  if (s.ignored_s < 1) return "nothing left out";
  const why: string[] = [];
  if (s.warmup_s >= 1) why.push("start-up");
  if (s.stalled_s >= 1) why.push("loading or paused");
  if ((s.qam_s ?? 0) >= 1) why.push("this menu open");
  if (s.menus_s >= 1) why.push(`menus at ${Math.round(s.menu_fps ?? s.top_fps ?? 0)} FPS`);
  return `${duration(s.ignored_s)} left out (${why.join(", ")})`;
}

// The session's FPS every 30 s, menus left out in brackets, so a wrong guess is easy to spot
const TIMELINE_MAX = 80;
export const timelineText = (s: FpsSummary | undefined | null): string => {
  const t = s?.timeline ?? [];
  if (!t.length) return "";
  const shown = t.slice(-TIMELINE_MAX).map(([, f, m]) => (m ? `[${f}]` : `${f}`));
  return `FPS every 30 s${t.length > TIMELINE_MAX ? " (last 40 min)" : ""}, menus left out in brackets: ${shown.join(" ")}`;
};

// Frame times: the average restates the FPS (1000 / FPS); the 1% low says how smooth it was
export const pacingText = (s: FpsSummary | undefined | null): string => {
  if (!s || s.avg_ms == null) return "";
  const low = s.low1_ms != null && s.low1_fps != null ? ` · 1% low ${s.low1_fps} FPS (${s.low1_ms} ms)` : "";
  return `Frame time ${s.avg_ms} ms${low}`;
};

const PACING_INFO =
  "Frame time is how long each frame stays on screen: the average is 1000 / FPS. The 1% low is the frame time the slowest 1% of frames reach, shown as FPS too: the closer it is to the average, the smoother the game feels. A big gap means stutter. Frame times are of frames on screen, generated frames included, so they show pacing, not input latency.";

const fgText = (s: FpsSummary) => `Frame gen: ${s.fg || "none known"}.`;

export const SHARE_DESCRIPTION =
  "Shares the average and 1% low FPS MultiFrameGen measures in Steam games, with the Use option, frame gen setting and device " +
  "type. Turn this on to see what others get with the same game and device.";

// a community result for the same Use choice and frame gen as a local one
const communityFor = (results: CommunityResult[], choice: GameChoice, fg: string) =>
  results.find((r) => r.choice === choice && (r.fg || "") === (fg || ""));
const communityText = (r: CommunityResult | undefined) =>
  r ? ` Community: ${r.avg} FPS${r.low1 != null ? `, 1% low ${r.low1}` : ""} (${r.count} reports).` : "";

const MEASURE_INFO =
  "Measures the running game's FPS and reads its frame gen settings. Switch it off to check it doesn't cost " +
  "performance; results so far are kept.";
const COMMUNITY_INFO = "Shows the average other players get in this game on the same device type, next to your results.";

/**
 * Average output FPS (every frame on screen, generated frames included) under "Currently set", with its details
 * behind an ⓘ button. `children` (the Use button) goes under it; the FPS switches, the Compare FPS results button (results on the settings page), the community list,
 * switches and the game's own frame gen come after that. While the game
 * runs, the session so far; afterwards, the last session with the game's current Use choice, with the frame gen it
 * ran with. Below it, the game's own frame gen as set in the game (the plugin can't read in-game settings). Kept in
 * the plugin; only with "Share FPS results" on is a finished session's average shared.
 */
export function FpsLine({
  appid,
  choice,
  running,
  label,
  hidden,
  children,
}: {
  appid: string;
  choice: GameChoice;
  running: boolean;
  label: (c: GameChoice) => string;
  hidden?: boolean;
  children?: ReactNode;
}) {
  const [status, setStatus] = useState<FpsStatus | null>(null);
  const [reload, setReload] = useState(0);
  const visible = useQuickAccessVisible();
  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    const load = () =>
      fpsStatus(appid)
        .then((s) => {
          if (!cancelled) setStatus(s);
        })
        .catch(() => {});
    load();
    const id = setInterval(load, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [appid, reload, visible]);
  useEffect(() => setStatus(null), [appid]);
  const [sharing, setSharing] = useState<FpsSharing | null>(null);
  const [community, setCommunity] = useState<CommunityFps | null>(null);
  useEffect(() => {
    getFpsSharing()
      .then(setSharing)
      .catch((e) => logError(`get_fps_sharing: ${e}`));
  }, []);
  useEffect(() => {
    setCommunity(null);
    if (!sharing?.community) return;
    let cancelled = false;
    fpsCommunity(appid)
      .then((c) => {
        if (!cancelled) setCommunity(c);
      })
      .catch((e) => logError(`fps_community: ${e}`));
    return () => {
      cancelled = true;
    };
  }, [appid, sharing?.community]);
  if (!status || hidden) return <>{children}</>;

  const device = status.device ? ` · ${status.device}` : "";
  const communityResults = community?.results ?? [];
  const saved = Object.values(status.saved)
    .filter((s) => s?.avg_fps != null)
    .sort((a, b) => b.started - a.started);
  const last = saved.find((s) => s.choice === choice);
  const others = saved
    .filter((s) => s !== last)
    .map((s) => `${label(s.choice)}${s.fg ? ` (${s.fg})` : ""} ${s.avg_fps}`);
  const othersText = others.length
    ? ` ${others.length} other result${others.length > 1 ? "s" : ""} under Compare FPS results.`
    : "";

  let title: string | null = null;
  let pacing = "";
  let about = "";
  if (!status.capture && !(running && status.live)) {
    title = last ? `Average output FPS: ${last.avg_fps} (measuring is off)` : null;
    pacing = pacingText(last);
    about = last ? `Last session with ${label(choice)}. ${fgText(last)}${othersText}${device}` : "";
  } else if (running && status.live) {
    const s = status.live;
    if (status.status === "unavailable") {
      title = "Output FPS: can't be measured here";
      about = `Needs Game Mode's gamescope with frame time queries (${status.error}).${device}`;
    } else if (s.avg_fps == null) {
      title = "Average output FPS: measuring…";
      const now =
        status.status === "menu"
          ? " Paused while this menu is open: close it and play for a minute."
          : status.status === "waiting"
            ? " The game isn't showing frames right now (loading or paused)."
            : "";
      about = `The first ${duration(30)} after the game starts and loading screens are left out.${now} ${s.fg ? fgText(s) : "Frame gen is checked after that."}${device}`;
    } else {
      title = `Average output FPS: ${s.avg_fps}`;
      pacing = pacingText(s);
      about = `This session so far (since frame gen last changed): ${duration(s.counted_s)} counted, ${ignoredText(s)}. ${fgText(s)} Counts every frame on screen, generated frames included.${device}`;
    }
  } else if (last) {
    title = `Average output FPS: ${last.avg_fps}`;
    pacing = pacingText(last);
    about = `Last session with ${label(choice)}: ${duration(last.counted_s)} counted, ${ignoredText(last)}. ${fgText(last)}${communityText(communityFor(communityResults, last.choice, last.fg))} Counts every frame on screen, generated frames included.${othersText}${device}`;
  } else if (others.length) {
    title = "Average output FPS: not measured with this option yet";
    about = `${othersText.trim()}${device}`;
  } else if (status.capture) {
    title = "Average output FPS: not measured yet";
    about = `Play the game for a minute or more with this option and the average shows here.${device}`;
  }

  const info = [
    about,
    pacing ? `${pacing}. ${PACING_INFO}` : PACING_INFO,
    timelineText(running && status.live ? status.live : last),
    "Frame gen set in the game (Settings, Game options): the game's own frame generation, saved with the FPS result.",
    `Measure FPS: ${MEASURE_INFO}`,
    `Share FPS results: ${SHARE_DESCRIPTION}`,
    `Show community FPS: ${COMMUNITY_INFO}`,
  ]
    .filter(Boolean)
    .join("\n\n");

  return (
    <>
      {title && (
        <PanelSectionRow>
          <InfoField label={title} description={pacing || undefined} info={info} infoTitle="Average output FPS" />
        </PanelSectionRow>
      )}
      {children}
      <PanelSectionRow>
        <ToggleField
          label="Measure FPS"
          checked={status.capture}
          onChange={(on) =>
            setFpsCapture(on, running ? appid : "")
              .then(() => setReload((n) => n + 1))
              .catch(() => {})
          }
        />
      </PanelSectionRow>
      {saved.length > 1 && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            description={`${saved.length} results for this game, best first, on the settings page.`}
            onClick={() => openSettings("fps", appid)}
          >
            Compare FPS results
          </ButtonItem>
        </PanelSectionRow>
      )}
      {sharing?.community && community && (
        <PanelSectionRow>
          <Field
            label={`Community FPS${status.device ? ` on ${status.device}` : ""}`}
            description={
              communityResults.length
                ? communityResults
                    .slice(0, 6)
                    .map((r) => `${r.avg} FPS${r.low1 != null ? ` (1% low ${r.low1})` : ""} · ${label(r.choice)}${r.fg ? ` (${r.fg})` : ""} · ${r.count} reports`)
                    .join("\n")
                : community.needs_share
                  ? "Community results show after this device shares its first result: play a Steam game for 2 minutes or more, then close it."
                  : community.error
                  ? `Couldn't load community results (${community.error}).`
                  : "No community results for this game on this device yet (each needs at least 3 reports)."
            }
            bottomSeparator="none"
          />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ToggleField
          label="Share FPS results"
          checked={!!sharing?.share}
          disabled={!sharing}
          onChange={(on) =>
            setFpsShare(on)
              .then(setSharing)
              .catch((e) => logError(`set_fps_share: ${e}`))
          }
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ToggleField
          label="Show community FPS"
          description={sharing?.share ? undefined : "Needs Share FPS results on."}
          checked={!!sharing?.community}
          disabled={!sharing?.share}
          onChange={(on) =>
            setFpsCommunity(on)
              .then(setSharing)
              .catch((e) => logError(`set_fps_community: ${e}`))
          }
        />
      </PanelSectionRow>
    </>
  );
}

const when = (t: number) =>
  new Date(t * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });

// The settings page's FPS results tab: every saved result for the game, best first, with the community average
export function FpsCompare({
  appid,
  choice,
  label,
}: {
  appid: string;
  choice: GameChoice | null;
  label: (c: GameChoice) => string;
}) {
  const [status, setStatus] = useState<FpsStatus | null>(null);
  const [community, setCommunity] = useState<CommunityFps | null>(null);
  useEffect(() => {
    let cancelled = false;
    fpsStatus(appid)
      .then((s) => !cancelled && setStatus(s))
      .catch(() => {});
    getFpsSharing()
      .then((sh) => (sh.community ? fpsCommunity(appid) : null))
      .then((c) => !cancelled && setCommunity(c))
      .catch((e) => logError(`fps_community: ${e}`));
    return () => {
      cancelled = true;
    };
  }, [appid]);
  if (!status) return null;
  const communityResults = community?.results ?? [];
  const saved = Object.values(status.saved)
    .filter((s) => s?.avg_fps != null)
    .sort((a, b) => b.started - a.started);
  const last = choice ? saved.find((s) => s.choice === choice) : undefined;
  const ranked = saved.slice().sort((a, b) => (b.avg_fps ?? 0) - (a.avg_fps ?? 0));
  return (
    <PanelSection title={`FPS results${status.device ? ` on ${status.device}` : ""}`}>
      {!ranked.length && (
        <PanelSectionRow>
          <Field label="No results yet" description="Play the game for a minute or more with Measure FPS on." />
        </PanelSectionRow>
      )}
      {ranked.map((s) => (
        <PanelSectionRow key={`${s.choice}|${s.fg}`}>
          <Field
            label={`${s.avg_fps} FPS · ${label(s.choice)}${s === last ? " (current)" : ""}`}
            description={`${pacingText(s) ? `${pacingText(s)}. ` : ""}Frame gen: ${s.fg || "none known"}.${communityText(communityFor(communityResults, s.choice, s.fg))} ${duration(s.counted_s)} counted, ${ignoredText(s)}. ${when(s.started)}`}
          />
        </PanelSectionRow>
      ))}
    </PanelSection>
  );
}

// The settings page's Game options tab: the game's own frame generation, as set in the game (the plugin can't read
// in-game settings, so it's guessed from the game's settings files unless picked here), saved with the FPS result
export function IngameFgPicker({ appid }: { appid: string }) {
  const [status, setStatus] = useState<FpsStatus | null>(null);
  const [detected, setDetected] = useState<IngameDetected | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    let cancelled = false;
    fpsStatus(appid)
      .then((s) => !cancelled && setStatus(s))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [appid, reload]);
  useEffect(() => {
    let cancelled = false;
    detectIngameFg(appid)
      .then((d) => !cancelled && setDetected(d))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [appid]);
  if (!status) return null;
  const found = status.ingame_detected ?? detected;
  const shortFile = (f: string) => f.split("/").slice(-2).join("/");
  const hitText = (hits: IngameDetected["hits"]) =>
    hits
      .slice(0, 4)
      .map((h) => `${h.key} = ${h.value || "(empty)"} (${shortFile(h.file)})`)
      .join("; ");
  const settingHits = found?.hits.filter((h) => !h.info) ?? [];
  const infoHits = found?.hits.filter((h) => h.info) ?? [];
  const foundText = !found
    ? "Searching the game's settings files…"
    : `${settingHits.length ? `Found in its settings: ${hitText(settingHits)}.` : "No frame gen setting found in its settings files."}${
        infoHits.length ? ` Not used (they say what the game supports): ${hitText(infoHits)}.` : ""
      }`;
  const autoLabel = `From the game's settings${found?.guess ? `: ${found.guess}` : found ? ": not found" : ""}`;
  const options = [{ data: "", label: autoLabel }].concat(
    status.ingame_fg_options.map((o) => ({ data: o, label: o })),
  );
  const pickIngame = (value: string) =>
    setIngameFg(appid, value)
      .then(() => setReload((n) => n + 1))
      .catch(() => {});

  return (
    <PanelSectionRow>
      <BelowDropdown
        label="Frame gen set in the game"
        description={`The game's own frame generation, saved with the FPS result. ${foundText} If that's wrong, pick what you set in the game.`}
        rgOptions={options}
        selectedOption={status.ingame_fg}
        onChange={(o) => pickIngame(String(o.data))}
      />
    </PanelSectionRow>
  );
}
