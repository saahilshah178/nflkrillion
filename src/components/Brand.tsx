import { GAME_NAME } from "@/lib/game";

/** The ball mark: a tilted football with a route trail. Decorative. */
export function BallMark({ className = "h-6 w-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true" focusable="false">
      <path d="M3 25.5 L9 19.5" stroke="#3ddc84" strokeWidth="2.4" strokeLinecap="round" opacity="0.55" />
      <path d="M2 20 L6 16" stroke="#3ddc84" strokeWidth="2.4" strokeLinecap="round" opacity="0.35" />
      <g transform="rotate(-40 18.5 13.5)">
        <ellipse cx="18.5" cy="13.5" rx="11" ry="6.6" fill="#ff5b14" />
        <path d="M13.5 13.5 H23.5" stroke="#f4f1e8" strokeWidth="1.6" strokeLinecap="round" />
        {[15.5, 18.5, 21.5].map((x) => (
          <path key={x} d={`M${x} 11.8 V15.2`} stroke="#f4f1e8" strokeWidth="1.4" strokeLinecap="round" />
        ))}
      </g>
    </svg>
  );
}

/** "GO LONG" wordmark. `size` picks the header or hero treatment. */
export function Wordmark({ size = "sm" }: { size?: "sm" | "lg" }) {
  if (size === "lg") {
    return (
      <span className="inline-flex items-center gap-3">
        <BallMark className="h-12 w-12 sm:h-14 sm:w-14" />
        <span className="font-display text-6xl leading-none font-black tracking-tight uppercase sm:text-7xl">
          Go <span className="text-blaze">Long</span>
        </span>
        <span className="sr-only">{GAME_NAME}</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2">
      <BallMark className="h-7 w-7" />
      <span className="font-display text-2xl leading-none font-extrabold tracking-tight uppercase" aria-hidden="true">
        Go <span className="text-blaze">Long</span>
      </span>
      <span className="sr-only">{GAME_NAME}</span>
    </span>
  );
}
