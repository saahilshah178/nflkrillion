import type { Metadata } from "next";
import { Suspense } from "react";
import { ClientOnly } from "@/components/ClientOnly";
import { PracticeGame } from "@/components/PracticeGame";
import { PanelSkeleton } from "@/components/Skeletons";

export const metadata: Metadata = {
  title: "Practice",
  description: "Endless Go Long questions from the whole bank. Sharpen your deep cuts between daily games.",
};

export default function PracticePage() {
  return (
    <Suspense
      fallback={
        <div>
          <h1 className="font-display text-5xl leading-none font-black uppercase">Practice</h1>
          <div className="mt-6">
            <PanelSkeleton rows={3} />
          </div>
        </div>
      }
    >
      <ClientOnly reason="Practice progress is stored in this browser.">
        <PracticeGame />
      </ClientOnly>
    </Suspense>
  );
}
