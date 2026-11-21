import type { Metadata } from "next";
import { Suspense } from "react";
import { ClientOnly } from "@/components/ClientOnly";
import { PanelSkeleton } from "@/components/Skeletons";
import { StatsView } from "@/components/StatsView";

export const metadata: Metadata = {
  title: "Stats",
  description: "Your Go Long drives, streaks, touchdowns and big plays.",
};

export default function StatsPage() {
  return (
    <div>
      <h1 className="font-display text-5xl leading-none font-black uppercase">Your stats</h1>
      <Suspense
        fallback={
          <div className="mt-6">
            <PanelSkeleton rows={4} />
          </div>
        }
      >
        <ClientOnly reason="Stats are stored in this browser.">
          <StatsView />
        </ClientOnly>
      </Suspense>
    </div>
  );
}
