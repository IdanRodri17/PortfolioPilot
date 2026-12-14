import type { MetadataRoute } from "next";

// V51: makes the app installable ("Add to Home Screen"). On iPhone, web push
// only works once the app is installed this way (iOS 16.4+).
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "PortfolioPilot",
    short_name: "PortfolioPilot",
    description: "הכסף של הבית במקום אחד: פנסיה, השתלמות, ביטוחים, מס והשקעות",
    lang: "he",
    dir: "rtl",
    start_url: "/finance",
    scope: "/",
    display: "standalone",
    background_color: "#f3f5f4",
    theme_color: "#0f6e64",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
