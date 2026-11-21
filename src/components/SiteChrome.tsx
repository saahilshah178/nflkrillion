import Link from "next/link";
import { Wordmark } from "./Brand";

function Icon({ name }: { name: "practice" | "stats" | "help" }) {
  const common = {
    viewBox: "0 0 24 24",
    className: "h-5 w-5",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 2,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  if (name === "practice")
    return (
      <svg {...common}>
        <circle cx="12" cy="12" r="8.5" />
        <circle cx="12" cy="12" r="4.5" />
        <circle cx="12" cy="12" r="0.8" fill="currentColor" />
      </svg>
    );
  if (name === "stats")
    return (
      <svg {...common}>
        <path d="M5 20 V11" />
        <path d="M12 20 V5" />
        <path d="M19 20 V14" />
      </svg>
    );
  return (
    <svg {...common}>
      <circle cx="12" cy="12" r="9" />
      <path d="M9.6 9.5 a2.5 2.5 0 1 1 3.4 2.3 c-.7.3-1 .8-1 1.5 V14" />
      <path d="M12 17.2 v.01" />
    </svg>
  );
}

const NAV = [
  { href: "/practice", label: "Practice", icon: "practice" },
  { href: "/stats", label: "Stats", icon: "stats" },
  { href: "/how-to-play", label: "How to play", icon: "help" },
] as const;

export function SiteHeader() {
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-night/85 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-3xl items-center justify-between px-4">
        <Link href="/" className="-mx-2 flex min-h-11 items-center rounded-lg px-2" aria-label="Go Long, today's game">
          <Wordmark />
        </Link>
        <nav aria-label="Main">
          <ul className="flex items-center gap-1">
            {NAV.map((item) => (
              <li key={item.href}>
                <Link
                  href={item.href}
                  className="flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-lg px-2.5 text-sm font-medium text-muted transition-colors hover:bg-white/5 hover:text-chalk"
                >
                  <Icon name={item.icon} />
                  <span className="sr-only sm:not-sr-only">{item.label}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="mt-auto border-t border-line">
      <div className="mx-auto max-w-3xl px-4 py-6 text-center text-xs leading-relaxed text-dim">
        <p>Go Long is an independent fan project, not affiliated with the NFL or its teams.</p>
        <p className="mt-1">
          Data from nflverse, Wikipedia and Wikidata. New game every day at midnight Eastern.
        </p>
      </div>
    </footer>
  );
}
