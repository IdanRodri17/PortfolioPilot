import localFont from "next/font/local";

// V55: the light serif line of the home screen ("the voice"): Frank Ruhl Libre,
// weight 300, Hebrew and Latin. Kept in the repo, with its licence, so that the
// build doesn't depend on one more download.
export const voiceFont = localFont({
  src: "./font/FrankRuhlLibre-Light.woff2",
  variable: "--font-voice",
  weight: "300",
  adjustFontFallback: "Times New Roman",
});
