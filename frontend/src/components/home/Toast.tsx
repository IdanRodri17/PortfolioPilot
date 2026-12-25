"use client";

/** V55: the short line that says what was just done, with a way back. */

import { useEffect } from "react";
import s from "./home.module.css";

export interface ToastData {
  id: number;
  text: string;
  undo?: () => void;
}

export type Say = (text: string, undo?: () => void) => void;

export function Toast({ toast, onClose }: { toast: ToastData | null; onClose: () => void }) {
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(onClose, toast.undo ? 9000 : 5500);
    return () => clearTimeout(timer);
  }, [toast, onClose]);
  // The live region stays in the page, so a screen reader hears what appears in it.
  return (
    <div className={s.toastSpot} role="status">
      {toast && (
        <div key={toast.id} className={s.toast}>
          <span>{toast.text}</span>
          {toast.undo && (
            <button
              type="button"
              onClick={() => {
                onClose();
                toast.undo?.();
              }}
            >
              ביטול
            </button>
          )}
        </div>
      )}
    </div>
  );
}
