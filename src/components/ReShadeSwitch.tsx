import { useEffect, useState } from "react";
import { PanelSectionRow, ToggleField } from "@decky/ui";
import { toaster } from "@decky/api";
import { reshadeStatus, setReshade, type ReShadeStatus } from "../api";
import { ProgressRow } from "./ProgressRow";

function toast(body: string) {
  toaster.toast({ title: "ReShade", body });
}

const ABOUT =
  "Effects such as sharpening (CAS, LumaSharpen), colour (Vibrance, Curves, Tonemap) and anti-aliasing (SMAA, FXAA) on top of the upscaler. OptiScaler loads ReShade, so it works with OptiScaler, HelixSR Scaler and ANR FG. In the game, hold L1 + R1 and press ☰ to open ReShade's menu and tick the effects you want. Effects cost some FPS. Close the game first.";

// Per-game Load ReShade switch, shown when the game has an OptiScaler copy from the plugin (multifg.reshade)
export function ReShadeSwitch({ appid, refresh }: { appid: string; refresh?: number }) {
  const [st, setSt] = useState<ReShadeStatus | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () => reshadeStatus(appid).then(setSt, () => setSt(null));
  useEffect(() => {
    setSt(null);
    load();
  }, [appid, refresh]);

  if (!st?.ok || (!st.available && !st.wanted)) return null;

  const toggle = async (on: boolean) => {
    setBusy(true);
    try {
      const r = await setReshade(appid, on);
      if (!r.ok) toast(r.error ?? "Couldn't switch it");
      else if (on && !r.games) toast("On. It goes into the game when OptiScaler is in it.");
      else if (on) toast("On. In the game, hold L1 + R1 and press ☰ for ReShade's menu.");
      else toast("Off. Your chosen effects are kept for next time.");
    } catch (e) {
      toast(String(e));
    } finally {
      setBusy(false);
      load();
    }
  };

  const description = st.blocked
    ? st.blocked
    : !st.available
    ? "On, but this game's current Use has no OptiScaler to load ReShade (OptiScaler, HelixSR Scaler or ANR FG)."
    : st.own_dll
    ? `${ABOUT} The game already has a ReShade64.dll of its own; that one is used.`
    : `${ABOUT} ReShade ${st.version ?? ""} is downloaded from reshade.me the first time.`;

  return (
    <>
      <PanelSectionRow>
        <ToggleField
          label="Load ReShade"
          description={description}
          checked={!!st.wanted}
          // when blocked it can still be switched off
          disabled={busy || (!!st.blocked && !st.wanted)}
          onChange={toggle}
        />
      </PanelSectionRow>
      {busy && <ProgressRow title="Setting up ReShade" detail="Downloading ReShade and its effects the first time" />}
    </>
  );
}
