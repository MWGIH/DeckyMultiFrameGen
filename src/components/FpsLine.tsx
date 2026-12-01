import { useEffect, useState } from "react";
import { Field, PanelSectionRow } from "@decky/ui";
import { fpsStatus, type FpsStatus, type FpsSummary, type GameChoice } from "../api";

const POLL_MS = 2000;

function duration(s: number): string {
  if (s < 60) return `${Math.round(s)} s`;
  const min = Math.round(s / 60);
  if (min < 60) return `${min} min`;
  return `${Math.floor(min / 60)} h ${min % 60} min`;
}

// What was left out of the average and why, e.g. "3 min left out: start-up, menus at 90 FPS"
function ignoredText(s: FpsSummary): string {
  if (s.ignored_s < 1) return "nothing left out";
  const why: string[] = [];
  if (s.warmup_s >= 1) why.push("start-up");
  if (s.stalled_s >= 1) why.push("loading or paused");
  if (s.menus_s >= 1) why.push(`menus at ${Math.round(s.top_fps ?? 0)} FPS`);
  return `${duration(s.ignored_s)} left out (${why.join(", ")})`;
}

/**
 * Average output FPS (every frame on screen, generated frames included) under "Currently set": while the game
 * runs, the session so far; afterwards, the last session with the game's current Use choice. Kept in the plugin
 * only, nothing is sent anywhere.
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
  useEffect(() => {
    let cancelled = false;
    setStatus(null);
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
  }, [appid]);
  if (!status) return null;

  const device = status.device ? ` · ${status.device}` : "";
  const others = Object.entries(status.saved)
    .filter(([c, s]) => c !== choice && s?.avg_fps != null)
    .map(([c, s]) => `${label(c as GameChoice)} ${s!.avg_fps}`);
  const othersText = others.length ? ` Other options last time: ${others.join(", ")}.` : "";

  let title: string;
  let about: string;
  if (running && status.live) {
    const s = status.live;
    if (status.status === "unavailable") {
      title = "Output FPS: can't be measured here";
      about = `Needs Game Mode's gamescope with frame time queries (${status.error}).${device}`;
    } else if (s.avg_fps == null) {
      title = "Average output FPS: measuring…";
      about = `The first ${duration(20)} after the game starts and loading screens are left out.${device}`;
    } else {
      title = `Average output FPS: ${s.avg_fps}`;
      about = `This session so far: ${duration(s.counted_s)} counted, ${ignoredText(s)}. Counts every frame on screen, generated frames included.${device}`;
    }
  } else {
    const s = status.saved[choice];
    if (!s || s.avg_fps == null) {
      if (!others.length) return null;
      title = "Average output FPS: not measured with this option yet";
      about = `${othersText.trim()}${device}`;
    } else {
      title = `Average output FPS: ${s.avg_fps}`;
      about = `Last session with ${label(choice)}: ${duration(s.counted_s)} counted, ${ignoredText(s)}. Counts every frame on screen, generated frames included.${othersText}${device}`;
    }
  }
  return (
    <PanelSectionRow>
      <Field label={title} description={about} bottomSeparator="none" />
    </PanelSectionRow>
  );
}
