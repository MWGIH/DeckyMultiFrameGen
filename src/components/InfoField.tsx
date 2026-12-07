import type { ReactNode } from "react";
import { ConfirmModal, DialogButton, Field, showModal } from "@decky/ui";

// Opens a longer explanation in a Steam dialog, so the panel itself stays short
export function showInfo(title: string, text: string) {
  showModal(
    <ConfirmModal
      strTitle={title}
      strDescription={<div style={{ whiteSpace: "pre-line" }}>{text}</div>}
      bAlertDialog
    />,
  );
}

// A row with a label and a small round ⓘ button on the right that opens the explanation
export function InfoField({
  label,
  info,
  infoTitle,
  description,
}: {
  label: ReactNode;
  info: string;
  infoTitle: string;
  description?: ReactNode;
}) {
  return (
    <Field label={label} description={description} bottomSeparator="none">
      <DialogButton
        onClick={() => showInfo(infoTitle, info)}
        style={{
          minWidth: 0,
          width: "32px",
          height: "32px",
          padding: 0,
          borderRadius: "16px",
          fontWeight: "bold",
          fontFamily: "serif",
        }}
      >
        i
      </DialogButton>
    </Field>
  );
}
