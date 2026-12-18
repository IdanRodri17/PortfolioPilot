import type { Metadata, Viewport } from "next";
import { Rubik, Heebo } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";

// V50 theme C: Rubik for headings and figures, Heebo for text. Both carry real
// Hebrew glyphs (the old Spectral / Hanken Grotesk / JetBrains Mono did not, so
// Hebrew fell back to the system font). CSS variables feed globals.css.
const rubik = Rubik({
  variable: "--font-rubik",
  weight: ["400", "500", "600", "700"],
  subsets: ["hebrew", "latin"],
});

const heebo = Heebo({
  variable: "--font-heebo",
  weight: ["400", "500", "600", "700"],
  subsets: ["hebrew", "latin"],
});

export const metadata: Metadata = {
  title: "PortfolioPilot",
  description: "הכסף של הבית במקום אחד",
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
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
