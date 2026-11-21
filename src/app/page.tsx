import { Suspense } from "react";
import { ClientOnly } from "@/components/ClientOnly";
import { DailyGame } from "@/components/DailyGame";
import { GameSkeleton } from "@/components/Skeletons";

export default function Home() {
  return (
    <Suspense fallback={<GameSkeleton />}>
      <ClientOnly reason="Today's drive is stored in this browser.">
        <DailyGame />
      </ClientOnly>
    </Suspense>
  );
}
