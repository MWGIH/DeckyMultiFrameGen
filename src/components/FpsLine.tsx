import { useEffect, useState } from "react";
import { Field, PanelSectionRow, ToggleField } from "@decky/ui";
import { useQuickAccessVisible } from "@decky/api";
import {
  detectIngameFg,
  fpsStatus,
  setFpsCapture,
  setIngameFg,
  type FpsStatus,
  type FpsSummary,
  type GameChoice,
  type IngameDetected,
} from "../api";
import { BelowDropdown } from "./BelowDropdown";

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
  if (s.menus_s >= 1) why.push(`menus at ${Math.round(s.top_fps ?? 0)} FPS`);
  return `${duration(s.ignored_s)} left out (${why.join(", ")})`;
}

const fgText = (s: FpsSummary) => `Frame gen: ${s.fg || "none known"}.`;

/**
 * Average output FPS (every frame on screen, generated frames included) under "Currently set": while the game
 * runs, the session so far; afterwards, the last session with the game's current Use choice, with the frame gen it
 * ran with. Below it, the game's own frame gen as set in the game (the plugin can't read in-game settings). Kept in
 * the plugin only, nothing is sent anywhere.
 */
export function FpsLine({
  appid,
  choice,
  running,
  label,
}: {
  appid: string;
  choice: GameChoice;
  running: boolean;
  label: (c: GameChoice) => string;
}) {
  const [status, setStatus] = useState<FpsStatus | null>(null);
  const [reload, setReload] = useState(0);
  const [compare, setCompare] = useState(false);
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
  const [detected, setDetected] = useState<IngameDetected | null>(null);
  useEffect(() => {
    setStatus(null);
    setDetected(null);
    let cancelled = false;
    detectIngameFg(appid)
      .then((d) => {
        if (!cancelled) setDetected(d);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [appid]);
  if (!status) return null;

  const device = status.device ? ` · ${status.device}` : "";
  const saved = Object.values(status.saved)
    .filter((s) => s?.avg_fps != null)
    .sort((a, b) => b.started - a.started);
  const last = saved.find((s) => s.choice === choice);
  const others = saved
    .filter((s) => s !== last)
    .map((s) => `${label(s.choice)}${s.fg ? ` (${s.fg})` : ""} ${s.avg_fps}`);
  const othersText = others.length
    ? ` ${others.length} other result${others.length > 1 ? "s" : ""} under Compare results.`
    : "";

  let title: string | null = null;
  let about = "";
  if (!status.capture && !(running && status.live)) {
    title = last ? `Average output FPS: ${last.avg_fps} (measuring is off)` : null;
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
      about = `This session so far: ${duration(s.counted_s)} counted, ${ignoredText(s)}. ${fgText(s)} Counts every frame on screen, generated frames included.${device}`;
    }
  } else if (last) {
    title = `Average output FPS: ${last.avg_fps}`;
    about = `Last session with ${label(choice)}: ${duration(last.counted_s)} counted, ${ignoredText(last)}. ${fgText(last)} Counts every frame on screen, generated frames included.${othersText}${device}`;
  } else if (others.length) {
    title = "Average output FPS: not measured with this option yet";
    about = `${othersText.trim()}${device}`;
  }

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

  const when = (t: number) =>
    new Date(t * 1000).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  const ranked = saved.slice().sort((a, b) => (b.avg_fps ?? 0) - (a.avg_fps ?? 0));

  return (
    <>
      {title && (
        <PanelSectionRow>
          <Field label={title} description={about} bottomSeparator="none" />
        </PanelSectionRow>
      )}
      {saved.length > 1 && (
        <PanelSectionRow>
          <ToggleField label="Compare results" checked={compare} onChange={setCompare} />
        </PanelSectionRow>
      )}
      {compare &&
        saved.length > 1 &&
        ranked.map((s) => (
          <PanelSectionRow key={`${s.choice}|${s.fg}`}>
            <Field
              label={`${s.avg_fps} FPS · ${label(s.choice)}${s === last ? " (current)" : ""}`}
              description={`Frame gen: ${s.fg || "none known"}. ${duration(s.counted_s)} counted, ${ignoredText(s)}. ${when(s.started)}`}
              bottomSeparator="none"
            />
          </PanelSectionRow>
        ))}
      <PanelSectionRow>
        <ToggleField
          label="Measure FPS"
          description="Measures the running game's FPS and reads its frame gen settings. Switch it off to check it doesn't cost performance; results so far are kept."
          checked={status.capture}
          onChange={(on) =>
            setFpsCapture(on, running ? appid : "")
              .then(() => setReload((n) => n + 1))
              .catch(() => {})
          }
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <BelowDropdown
          label="Frame gen set in the game"
          description={`The game's own frame generation, saved with the FPS result. ${foundText} If that's wrong, pick what you set in the game.`}
          rgOptions={options}
          selectedOption={status.ingame_fg}
          onChange={(o) => pickIngame(String(o.data))}
        />
      </PanelSectionRow>
    </>
  );
}
