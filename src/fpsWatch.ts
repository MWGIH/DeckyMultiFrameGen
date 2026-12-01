import { Router } from "@decky/ui";
import { fpsWatch } from "./api";

const POLL_MS = 2000;

/**
 * Tells the backend which game is running, so it measures that game's FPS even while the panel is closed.
 * Returns the function that stops it.
 */
export function startFpsWatch(): () => void {
  let last: string | null = null;
  const check = () => {
    const running = Router.MainRunningApp;
    const appid = running ? String(running.appid) : "";
    if (appid === last) return;
    last = appid;
    fpsWatch(appid).catch(() => {
      last = null; // try again next time
    });
  };
  check();
  const id = setInterval(check, POLL_MS);
  return () => {
    clearInterval(id);
    fpsWatch("").catch(() => {});
  };
}
