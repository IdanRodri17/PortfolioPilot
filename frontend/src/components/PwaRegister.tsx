"use client";

import { useEffect } from "react";

// V51: registers the service worker once per page load (push + install).
export function PwaRegister() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("/sw.js", { scope: "/", updateViaCache: "none" }).catch(() => {
      // Not fatal: the app works the same without it, only push is off.
    });
  }, []);
  return null;
}
