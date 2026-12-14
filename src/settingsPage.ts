import { Navigation } from "@decky/ui";

// The full-screen settings page: what's needed rarely or takes room (backends, a game's backend options, its FPS
// results, all of MAKO's settings, debug), so the Quick Access Menu keeps to the game, Use and FPS
export const SETTINGS_ROUTE = "/multifg-settings";

export type SettingsTab = "game" | "fps" | "mako" | "backends" | "debug";

// what the page opens on: the tab, and the game the Quick Access Menu was showing (the library page that picked it
// is no longer open once the settings page is)
let opening: { tab: SettingsTab; appid: string | null; name?: string } = { tab: "backends", appid: null };

export function settingsOpening() {
  return opening;
}

export function openSettings(tab: SettingsTab, appid: string | null, name?: string) {
  opening = { tab, appid, name };
  Navigation.Navigate(SETTINGS_ROUTE);
  Navigation.CloseSideMenus();
}
