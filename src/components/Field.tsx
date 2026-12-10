import { DRIVE_START_YARD, fieldPosition, tierInfo } from "@/lib/game";
import type { TierKey } from "@/lib/types";

export interface FieldPlay {
  yards: number;
  tier: TierKey;
}

export const TIER_COLOR: Record<TierKey, string> = {
  incomplete: "var(--color-tier-incomplete)",
  sneak: "var(--color-tier-sneak)",
  checkdown: "var(--color-tier-checkdown)",
  "first-down": "var(--color-tier-first-down)",
  chunk: "var(--color-tier-chunk)",
  "deep-shot": "var(--color-tier-deep-shot)",
  bomb: "var(--color-tier-bomb)",
  "hail-mary": "var(--color-tier-hail-mary)",
};

const W = 1200;
const H = 533;
/** x of a yard line: 0 = your goal line, 100 = theirs. */
const X = (line: number) => 100 + Math.max(0, Math.min(100, line)) * 10;
const GOAL_X = X(100);
const LANE_Y = [132, 200, 268, 336, 404];
const CHALK = "#f4f1e8";

/**
 * The drive chart: a full field (end zones, yard lines, numbers, hashes) with
 * one bar per play in its tier color and the ball at the current spot. The
 * drive starts on your own 20 and stops at the goal line: yards gained after
 * that still count in the total, and are noted in the end zone.
 * The newest bar draws itself and the ball follows when `animateLast` is set.
 */
export function Field({
  plays,
  animateLast = false,
  className = "",
}: {
  plays: FieldPlay[];
  animateLast?: boolean;
  className?: string;
}) {
  // Yard lines, not yards gained: every play starts where the last one ended.
  const starts: number[] = [];
  let spot = DRIVE_START_YARD;
  let total = 0;
  for (const p of plays) {
    starts.push(spot);
    spot = Math.min(100, spot + p.yards);
    total += p.yards;
  }
  const touchdown = spot >= 100;
  const ballX = X(spot);
  const ballY = plays.length ? LANE_Y[Math.min(plays.length, LANE_Y.length) - 1] : 268;
  const label =
    plays.length === 0
      ? `Football field. The ball is on your own ${DRIVE_START_YARD}.`
      : `Football field. ${plays
          .map((p, i) => `Play ${i + 1}: ${p.yards} yards`)
          .join(", ")}. Ball on ${fieldPosition(total)}.`;

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className={`block h-auto w-full select-none ${className}`}
      role="img"
      aria-label={label}
    >
      <defs>
        <linearGradient id="turf-shade" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#000" stopOpacity="0.18" />
          <stop offset="0.35" stopColor="#000" stopOpacity="0" />
          <stop offset="0.7" stopColor="#000" stopOpacity="0" />
          <stop offset="1" stopColor="#000" stopOpacity="0.25" />
        </linearGradient>
        <radialGradient id="lights" cx="0.5" cy="-0.2" r="1">
          <stop offset="0" stopColor="#fff" stopOpacity="0.14" />
          <stop offset="1" stopColor="#fff" stopOpacity="0" />
        </radialGradient>
      </defs>

      {/* Turf with 5-yard mowing stripes */}
      <rect x="0" y="0" width={W} height={H} fill="#176533" />
      {Array.from({ length: 20 }, (_, i) =>
        i % 2 === 0 ? <rect key={i} x={100 + i * 50} y="0" width="50" height={H} fill="#1c7a3d" /> : null,
      )}

      {/* End zones */}
      <rect x="0" y="0" width="100" height={H} fill="#0d2a4a" />
      <rect x="1100" y="0" width="100" height={H} fill="#5b1d08" />
      {touchdown ? <rect x="1100" y="0" width="100" height={H} fill="#ff5b14" className="endzone-lit" /> : null}
      <text
        x="50"
        y={H / 2}
        transform={`rotate(-90 50 ${H / 2})`}
        textAnchor="middle"
        dominantBaseline="central"
        className="font-display"
        fontSize="78"
        fontWeight="900"
        letterSpacing="18"
        fill={CHALK}
        opacity="0.22"
      >
        GO
      </text>
      <text
        x="1150"
        y={H / 2}
        transform={`rotate(90 1150 ${H / 2})`}
        textAnchor="middle"
        dominantBaseline="central"
        className="font-display"
        fontSize="78"
        fontWeight="900"
        letterSpacing="18"
        fill={touchdown ? "#fff" : "#ff7a3d"}
        opacity={touchdown ? 1 : 0.5}
      >
        LONG
      </text>

      <rect x="0" y="0" width={W} height={H} fill="url(#turf-shade)" />
      <rect x="0" y="0" width={W} height={H} fill="url(#lights)" />

      {/* Yard lines every 5, goal lines heavier */}
      {Array.from({ length: 21 }, (_, i) => (
        <line
          key={i}
          x1={100 + i * 50}
          x2={100 + i * 50}
          y1="0"
          y2={H}
          stroke={CHALK}
          strokeWidth={i === 0 || i === 20 ? 7 : 3}
          opacity={i === 0 || i === 20 ? 0.9 : 0.5}
        />
      ))}

      {/* Hash marks: sidelines and the two inbound rows, every yard */}
      <g stroke={CHALK} strokeWidth="2.5" opacity="0.45">
        {Array.from({ length: 99 }, (_, k) => {
          const yd = k + 1;
          if (yd % 5 === 0) return null;
          const x = X(yd);
          return (
            <g key={yd}>
              <line x1={x} x2={x} y1="6" y2="20" />
              <line x1={x} x2={x} y1={H - 20} y2={H - 6} />
              <line x1={x} x2={x} y1="230" y2="242" />
              <line x1={x} x2={x} y1="291" y2="303" />
            </g>
          );
        })}
      </g>

      {/* Numbers with direction arrows */}
      <g className="font-display" fontWeight="800" fill={CHALK} opacity="0.72">
        {[10, 20, 30, 40, 50, 60, 70, 80, 90].map((yd) => {
          const n = yd <= 50 ? yd : 100 - yd;
          const x = X(yd);
          const arrow = yd < 50 ? -1 : yd > 50 ? 1 : 0;
          return (
            <g key={yd}>
              <text x={x} y="86" textAnchor="middle" fontSize="58">
                {n}
              </text>
              <text x={x} y="484" textAnchor="middle" fontSize="58">
                {n}
              </text>
              {arrow !== 0 ? (
                <>
                  <path
                    d={`M${x + arrow * 42} 66 l${arrow * 10} -6 v12 Z`}
                    transform={arrow < 0 ? `rotate(180 ${x + arrow * 47} 66)` : undefined}
                  />
                  <path
                    d={`M${x + arrow * 42} 464 l${arrow * 10} -6 v12 Z`}
                    transform={arrow < 0 ? `rotate(180 ${x + arrow * 47} 464)` : undefined}
                  />
                </>
              ) : null}
            </g>
          );
        })}
      </g>

      <rect x="3" y="3" width={W - 6} height={H - 6} fill="none" stroke={CHALK} strokeWidth="6" opacity="0.9" />

      {/* Drive chart */}
      {plays.map((p, i) => {
        const isNew = animateLast && i === plays.length - 1;
        const y = LANE_Y[Math.min(i, LANE_Y.length - 1)];
        const x0 = X(starts[i]);
        const color = TIER_COLOR[p.tier];
        const w = Math.max(0, X(starts[i] + p.yards) - x0);
        if (p.yards <= 0) {
          return (
            <g key={i} className={isNew ? "field-label-new" : undefined}>
              <circle cx={x0} cy={y} r="17" fill="#060b16" stroke={color} strokeWidth="5" />
              <path
                d={`M${x0 - 6} ${y - 6} L${x0 + 6} ${y + 6} M${x0 + 6} ${y - 6} L${x0 - 6} ${y + 6}`}
                stroke={CHALK}
                strokeWidth="4"
                strokeLinecap="round"
              />
            </g>
          );
        }
        const isLast = i === plays.length - 1;
        if (w < 70 && x0 + w >= GOAL_X) {
          // The drive is at the goal line: no room for a bar, so the gain is noted in the end zone.
          return (
            <g key={i}>
              {w > 0 ? (
                <rect
                  x={x0}
                  y={y - 17}
                  width={w}
                  height="34"
                  rx={Math.min(17, w / 2)}
                  fill={color}
                  stroke="#060b16"
                  strokeWidth="5"
                  paintOrder="stroke"
                  className={isNew ? "field-bar-new" : undefined}
                />
              ) : null}
              <text
                x={GOAL_X + (isLast ? 34 : 14)}
                y={y}
                dominantBaseline="central"
                textAnchor="start"
                className={`font-display ${isNew ? "field-label-new" : ""}`}
                fontWeight="800"
                fontSize="36"
                fill={CHALK}
                stroke="#060b16"
                strokeWidth={6}
                paintOrder="stroke"
              >
                +{p.yards}
              </text>
            </g>
          );
        }
        const labelInside = x0 + w + (isLast ? 110 : 80) > GOAL_X;
        return (
          <g key={i}>
            <rect
              x={x0}
              y={y - 17}
              width={w}
              height="34"
              rx="17"
              fill={color}
              stroke="#060b16"
              strokeWidth="5"
              paintOrder="stroke"
              className={isNew ? "field-bar-new" : undefined}
            />
            <text
              x={labelInside ? x0 + w - (isLast ? 34 : 14) : x0 + w + (isLast ? 34 : 12)}
              y={y}
              dominantBaseline="central"
              textAnchor={labelInside ? "end" : "start"}
              className={`font-display ${isNew ? "field-label-new" : ""}`}
              fontWeight="800"
              fontSize="36"
              fill={labelInside ? "#060b16" : CHALK}
              stroke={labelInside ? undefined : "#060b16"}
              strokeWidth={labelInside ? undefined : 6}
              paintOrder="stroke"
            >
              +{p.yards}
            </text>
          </g>
        );
      })}

      {/* Line of scrimmage and the ball */}
      <g className={animateLast ? "field-move" : undefined} style={{ transform: `translateX(${ballX}px)` }}>
        <line x1="0" x2="0" y1="6" y2={H - 6} stroke="#5fd0ff" strokeWidth="6" opacity="0.9" />
      </g>
      <g
        className={animateLast ? "field-move" : undefined}
        style={{ transform: `translate(${ballX}px, ${ballY}px)` }}
      >
        <ellipse cx="0" cy="0" rx="25" ry="15" fill="#8b4a22" stroke="#060b16" strokeWidth="5" paintOrder="stroke" />
        <path d="M-11 0 H11" stroke={CHALK} strokeWidth="3" strokeLinecap="round" />
        <path d="M-6 -4 V4 M0 -4 V4 M6 -4 V4" stroke={CHALK} strokeWidth="2.5" strokeLinecap="round" />
      </g>
    </svg>
  );
}

export function FieldCaption({ yards, plays }: { yards: number; plays: number }) {
  return (
    <p className="flex items-center justify-between text-sm text-muted">
      <span>
        Ball on <strong className="font-semibold text-chalk">{fieldPosition(yards)}</strong>
      </span>
      <span className="tabular">
        {yards} {yards === 1 ? "yard" : "yards"} · {plays} of 5 plays
      </span>
    </p>
  );
}

export function tierColor(key: TierKey): string {
  return TIER_COLOR[key];
}

export function tierLabel(key: TierKey): string {
  return tierInfo(key).label;
}
