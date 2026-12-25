import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { Providers } from "./providers";
import { PwaRegister } from "@/components/PwaRegister";

// V50 theme C: Rubik for headings and figures, Heebo for text. Both carry real
// Hebrew glyphs (the old Spectral / Hanken Grotesk / JetBrains Mono did not, so
// Hebrew fell back to the system font). CSS variables feed globals.css.
//
// One variable file per font, Hebrew and Latin together, kept in the repo with
// the licences: next/font's Google loader downloads them on every build, and
// that made builds fail at random. They are Google Fonts' own files (Rubik v31,
// Heebo v28), cut to its hebrew, latin and latin-ext characters with the
// text= parameter of the css2 API.
const rubik = localFont({
  src: "./fonts/Rubik.woff2",
  variable: "--font-rubik",
  weight: "400 700",
});

const heebo = localFont({
  src: "./fonts/Heebo.woff2",
  variable: "--font-heebo",
  weight: "400 700",
});

export const metadata: Metadata = {
  title: "PortfolioPilot",
  description: "הכסף של הבית במקום אחד",
  // V51: installable on iPhone via Add to Home Screen.
  appleWebApp: { capable: true, title: "PortfolioPilot", statusBarStyle: "default" },
  icons: { apple: "/icons/apple-touch-icon.png" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f3f5f4" },
    { media: "(prefers-color-scheme: dark)", color: "#0e1514" },
  ],
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="he"
      dir="rtl"
      className={`${rubik.variable} ${heebo.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <PwaRegister />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
