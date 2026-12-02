import { useEffect, useState } from "react";
import { ButtonItem, Field, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import {
  getInstallCount,
  logError,
  setInstallCount,
  setInstallNoticeSeen,
  type InstallCountStatus,
} from "../api";

export const INSTALL_NOTICE =
  "MultiFrameGen lets us know it's installed on this device type. Nothing personal is sent. You can turn this off in Backends.";

const DESCRIPTION =
  "Lets us know the plugin is installed on this device type (for example Steam Deck OLED). When the plugin is " +
  "installed or updated, it sends a random ID, the plugin version, the device type and your SteamOS version. It " +
  "doesn't send your games, settings, Steam account or anything else that identifies you, and your IP address isn't " +
  "stored. Turning it off or uninstalling the plugin marks this device's record as removed, and the record is " +
  "permanently deleted 30 days later.";

// shared between the notice at the top and the switch in Backends, so both show the same state
let current: InstallCountStatus | null = null;
const listeners = new Set<(s: InstallCountStatus) => void>();
const publish = (s: InstallCountStatus) => {
  current = s;
  listeners.forEach((l) => l(s));
};

function useInstallCount(): InstallCountStatus | null {
  const [status, setStatus] = useState(current);
  useEffect(() => {
    listeners.add(setStatus);
    getInstallCount()
      .then(publish)
      .catch((e) => logError(`get_install_count: ${e}`));
    return () => {
      listeners.delete(setStatus);
    };
  }, []);
  return status;
}

// Shown once, at the top of the panel, to new and existing installs alike
export function InstallCountNotice() {
  const status = useInstallCount();
  if (!status || status.notice_seen || !status.enabled) return null;
  const ok = () => {
    publish({ ...status, notice_seen: true });
    setInstallNoticeSeen().catch((e) => logError(`set_install_notice_seen: ${e}`));
  };
  return (
    <PanelSection>
      <PanelSectionRow>
        <Field label="Anonymous install count" description={INSTALL_NOTICE} bottomSeparator="none" />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={ok}>
          OK
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
}

// The switch, at the bottom of Backends
export function InstallCountToggle() {
  const status = useInstallCount();
  const [busy, setBusy] = useState(false);
  const toggle = async (on: boolean) => {
    if (!status) return;
    setBusy(true);
    publish({ ...status, enabled: on, notice_seen: true });
    try {
      publish(await setInstallCount(on));
    } catch (e) {
      logError(`set_install_count: ${e}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <PanelSectionRow>
      <ToggleField
        label="Anonymous install count"
        description={DESCRIPTION}
        checked={!!status?.enabled}
        disabled={!status || busy}
        onChange={toggle}
      />
    </PanelSectionRow>
  );
}
