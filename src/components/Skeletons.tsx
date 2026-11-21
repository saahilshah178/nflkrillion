import { Wordmark } from "./Brand";
import { Field } from "./Field";
import { HowItWorks } from "./HowItWorks";

/** Static stand-in for the pre-snap screen, shaped like it so nothing jumps on load. */
export function GameSkeleton() {
  return (
    <div aria-busy="true">
      <div className="pt-2 text-center sm:pt-6">
        <h1>
          <Wordmark size="lg" />
        </h1>
        <p className="mt-3 flex justify-center text-sm" aria-hidden="true">
          <span className="inline-block h-5 w-56 animate-pulse rounded bg-white/10" />
        </p>
      </div>
      <div className="mt-6 overflow-hidden rounded-xl shadow-[0_24px_60px_-24px_rgba(0,0,0,0.95)] ring-1 ring-white/10">
        <Field plays={[]} />
      </div>
      <div className="mx-auto mt-6 max-w-xl">
        <HowItWorks />
        <div className="mt-6">
          <div className="flex h-14 w-full items-center justify-center rounded-xl bg-blaze/40 text-lg font-bold text-white/80">
            Taking the field…
          </div>
          <p className="mt-2 text-center text-xs text-dim">&nbsp;</p>
        </div>
      </div>
    </div>
  );
}

export function PanelSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div aria-busy="true" className="space-y-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-16 animate-pulse rounded-2xl bg-white/[0.06]" />
      ))}
    </div>
  );
}
