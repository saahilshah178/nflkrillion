import localFont from "next/font/local";

/** Condensed scoreboard face for numbers, headings and the wordmark. */
export const display = localFont({
  src: "../../node_modules/@fontsource-variable/big-shoulders/files/big-shoulders-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-bigshoulders",
  display: "swap",
  adjustFontFallback: "Arial",
});

/** Readable body text. */
export const sans = localFont({
  src: "../../node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-inter",
  display: "swap",
  adjustFontFallback: "Arial",
});
