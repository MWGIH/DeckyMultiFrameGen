import { useEffect, useState } from "react";
import type { AnrStatus, Fsr4Status, HelixStatus, OptiStatus } from "./api";

// The backends' install status, polled once by the Quick Access Menu panel (which stays mounted) and read by the
// settings page too, so a finished install's toast or restart prompt comes once, not once per view
export type SharedStatus = {
  helix: HelixStatus | null;
  opti: OptiStatus | null;
  fsr4: Fsr4Status | null;
  anr: AnrStatus | null;
  refreshHelix: () => void;
  refreshOpti: () => void;
  refreshFsr4: () => void;
  refreshAnr: () => void;
};

const noop = () => undefined;
let current: SharedStatus = {
  helix: null,
  opti: null,
  fsr4: null,
  anr: null,
  refreshHelix: noop,
  refreshOpti: noop,
  refreshFsr4: noop,
  refreshAnr: noop,
};
const listeners = new Set<(s: SharedStatus) => void>();

export function publishStatus(next: SharedStatus) {
  current = next;
  listeners.forEach((l) => l(next));
}

export function useSharedStatus(): SharedStatus {
  const [status, setStatus] = useState(current);
  useEffect(() => {
    listeners.add(setStatus);
    setStatus(current);
    return () => {
      listeners.delete(setStatus);
    };
  }, []);
  return status;
}
