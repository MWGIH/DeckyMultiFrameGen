import { useCallback, useEffect, useRef, useState } from "react";
import { Router, type AppOverview } from "@decky/ui";
import type { ProfileResult } from "../api/makoApi";
import { DEFAULT_PROFILE_NAME } from "../config/configSchema";
import type { SessionSnapshot } from "./panelSnapshot";

const PROFILE_SYNC_INTERVAL_MS = 2000;

// Decky MultiFrameGen: the profile picked to edit with no game running, kept
// for this plugin load. Our panel remounts MAKO's controls whenever the Quick
// Access Menu hides and shows again (opening the profile dropdown can do that),
// and a fresh panel follows the backend's idle selection, which is Default, so
// the pick snapped back (issue #64). A remount with no game running starts from
// this pick instead; a running game or stream clears it, as upstream follows the
// backend after those.
let idleEditingProfile: string | null = null;
// Opening MAKO's profile dropdown in the Quick Access Menu can hide the menu
// for a moment, which unmounts the panel before the pick lands (#67): the pick
// then finishes on the old panel while the new one has already followed the
// backend to Default. So the pick is noted as soon as it is made and handed to
// whichever panel is mounted now.
const idlePickListeners = new Set<(profileName: string) => void>();

export function noteIdleProfilePick(profileName: string) {
  if (Router.MainRunningApp) return;
  idleEditingProfile = profileName;
  idlePickListeners.forEach((listener) => listener(profileName));
}

interface ProfileSessionOptions {
  isInstalled: boolean;
  loadProfileConfig: (profileName?: string) => Promise<void>;
  syncCurrentProfile: (appId?: string) => Promise<ProfileResult>;
  // Shown until the first sync; restorePanel() checks it is the same app.
  restored?: SessionSnapshot | null;
}

/**
 * Coordinates the profile being edited with Decky's running-game state.
 *
 * A live game locks the editor to its resolved profile. After that game exits,
 * the editor follows the backend's idle selection exactly once. Native streams
 * retain their selected profile on exit. Offline choices remain until launch.
 * A restored session only seeds what is shown: the first sync still follows
 * the backend exactly as on a fresh panel. profileSynced reports that a sync
 * or a manual selection has confirmed the editing profile.
 */
export function useProfileSession({
  isInstalled,
  loadProfileConfig,
  syncCurrentProfile,
  restored,
}: ProfileSessionOptions) {
  const [mainRunningApp, setMainRunningApp] = useState<AppOverview | undefined>(
    () =>
      restored?.gameRunning ? (Router.MainRunningApp ?? undefined) : undefined,
  );
  const [keptIdlePick] = useState(
    () =>
      (!Router.MainRunningApp &&
        !restored?.gameRunning &&
        !restored?.remotePlayRunning &&
        idleEditingProfile) ||
      null,
  );
  const restoredProfile =
    keptIdlePick ?? restored?.profile ?? DEFAULT_PROFILE_NAME;
  const [editingProfile, setEditingProfile] = useState<string>(restoredProfile);
  const editingProfileRef = useRef<string>(restoredProfile);
  const gameWasRunningRef = useRef(false);
  const lastRunningAppRef = useRef<AppOverview | undefined>(undefined);
  const remoteWasRunningRef = useRef(false);
  const initializedProfileRef = useRef(Boolean(keptIdlePick));
  const selectionRevisionRef = useRef(0);
  const [profileSynced, setProfileSynced] = useState(false);
  const [remotePlayRunning, setRemotePlayRunning] = useState(
    restored?.remotePlayRunning ?? false,
  );
  const lastPowerSource = useRef<string | undefined>(undefined);
  const [powerSource, setPowerSource] = useState<string | undefined>(undefined);

  useEffect(() => {
    if (isInstalled) {
      void loadProfileConfig(editingProfileRef.current);
    }
  }, [isInstalled, loadProfileConfig]);

  useEffect(() => {
    let cancelled = false;
    let syncInFlight = false;

    const checkRunningApp = async () => {
      const runningApp = Router.MainRunningApp;
      if (syncInFlight) return;

      syncInFlight = true;
      const selectionRevision = selectionRevisionRef.current;
      try {
        const result = await syncCurrentProfile(
          runningApp ? String(runningApp.appid) : undefined,
        );
        if (
          !cancelled &&
          result.success &&
          selectionRevision === selectionRevisionRef.current
        ) {
          const remoteRunning = Boolean(result.remote_play_running);
          // Steam can briefly report no running app. The backend keeps a game
          // it saw live moments ago, so keep showing that game meanwhile.
          const shownApp =
            runningApp ??
            (result.game_running && !remoteRunning
              ? lastRunningAppRef.current
              : undefined);
          const gameIsRunning = Boolean(
            result.game_running && (shownApp || remoteRunning),
          );
          setRemotePlayRunning(remoteRunning);
          const nextEditingProfile = gameIsRunning
            ? result.profile_name || DEFAULT_PROFILE_NAME
            : remoteWasRunningRef.current
              ? result.profile_name || editingProfileRef.current
              : gameWasRunningRef.current
                ? result.profile_name || DEFAULT_PROFILE_NAME
                : !initializedProfileRef.current
                  ? result.profile_name
                  : undefined;
          initializedProfileRef.current = true;
          const editingProfileChanged = Boolean(
            nextEditingProfile &&
            nextEditingProfile !== editingProfileRef.current,
          );

          // On exit, reset the editor before unlocking profile controls. On
          // launch, lock controls before following the detected game profile.
          if (!gameIsRunning && editingProfileChanged && nextEditingProfile) {
            editingProfileRef.current = nextEditingProfile;
            setEditingProfile(nextEditingProfile);
          }
          lastRunningAppRef.current =
            gameIsRunning && !remoteRunning ? shownApp : undefined;
          setMainRunningApp(lastRunningAppRef.current);
          gameWasRunningRef.current = gameIsRunning;
          remoteWasRunningRef.current = remoteRunning;
          if (gameIsRunning || remoteRunning) idleEditingProfile = null;
          if (gameIsRunning && editingProfileChanged && nextEditingProfile) {
            editingProfileRef.current = nextEditingProfile;
            setEditingProfile(nextEditingProfile);
          }
          const powerChanged =
            Boolean(result.power_source) &&
            lastPowerSource.current !== undefined &&
            result.power_source !== lastPowerSource.current;
          lastPowerSource.current =
            result.power_source || lastPowerSource.current || "";
          setPowerSource(result.power_source || "");
          setProfileSynced(true);
          if (editingProfileChanged && nextEditingProfile) {
            await loadProfileConfig(nextEditingProfile);
          } else if (gameIsRunning && powerChanged) {
            await loadProfileConfig(editingProfileRef.current);
          }
        }
      } finally {
        syncInFlight = false;
      }
    };

    void checkRunningApp();
    const interval = setInterval(
      () => void checkRunningApp(),
      PROFILE_SYNC_INTERVAL_MS,
    );
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [loadProfileConfig, syncCurrentProfile]);

  useEffect(() => {
    const listener = (profileName: string) => {
      if (profileName === editingProfileRef.current) return;
      selectionRevisionRef.current += 1;
      initializedProfileRef.current = true;
      editingProfileRef.current = profileName;
      setEditingProfile(profileName);
      setProfileSynced(true);
      void loadProfileConfig(profileName);
    };
    idlePickListeners.add(listener);
    return () => {
      idlePickListeners.delete(listener);
    };
  }, [loadProfileConfig]);

  const selectEditingProfile = useCallback((profileName: string) => {
    selectionRevisionRef.current += 1;
    if (!Router.MainRunningApp) idleEditingProfile = profileName;
    initializedProfileRef.current = true;
    editingProfileRef.current = profileName;
    setEditingProfile(profileName);
    setProfileSynced(true);
  }, []);

  const getEditingProfile = useCallback(() => editingProfileRef.current, []);

  return {
    mainRunningApp,
    remotePlayRunning,
    powerSource,
    editingProfile,
    profileSynced,
    selectEditingProfile,
    getEditingProfile,
  };
}
