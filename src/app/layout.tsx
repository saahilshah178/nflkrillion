import type { Metadata, Viewport } from "next";
import { SiteFooter, SiteHeader } from "@/components/SiteChrome";
import { GAME_NAME, GAME_TAGLINE } from "@/lib/game";
import { display, sans } from "./fonts";
import "./globals.css";

const description =
  "Five NFL trivia prompts a day. Any right answer moves the ball, but the rarer your answer, the more yards it gains. Can you drive 80 yards for the touchdown?";

export const metadata: Metadata = {
  // Without NEXT_PUBLIC_SITE_URL, Next.js falls back to the Vercel production URL (or localhost).
  ...(process.env.NEXT_PUBLIC_SITE_URL ? { metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL) } : {}),
  title: {
    default: `${GAME_NAME}: the daily NFL trivia drive`,
    template: `%s · ${GAME_NAME}`,
  },
  description,
  applicationName: GAME_NAME,
  openGraph: {
    type: "website",
    siteName: GAME_NAME,
    title: `${GAME_NAME}: the daily NFL trivia drive`,
    description: GAME_TAGLINE,
  },
  twitter: {
    card: "summary_large_image",
    title: `${GAME_NAME}: the daily NFL trivia drive`,
    description: GAME_TAGLINE,
  },
  appleWebApp: { title: GAME_NAME, statusBarStyle: "black-translucent" },
  formatDetection: { telephone: false },
};

export const viewport: Viewport = {
  themeColor: "#060b16",
  colorScheme: "dark",
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${display.variable} ${sans.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <a
          href="#main"
          className="sr-only z-50 rounded-lg bg-chalk px-4 py-2 font-semibold text-night focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        >
          Skip to content
        </a>
        <SiteHeader />
        <main id="main" className="mx-auto flex w-full max-w-3xl flex-1 flex-col px-4 pt-4 pb-10 sm:pt-6">
          {children}
        </main>
        <SiteFooter />
      </body>
    </html>
  );
}
