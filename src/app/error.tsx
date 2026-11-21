"use client";

import { useEffect } from "react";
import { Button, ButtonLink } from "@/components/ui";

export default function Error({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div className="py-16 text-center">
      <p className="font-display text-6xl font-black text-blaze uppercase">Fumble</p>
      <h1 className="mt-2 text-xl font-bold">Something went wrong on that play.</h1>
      <p className="mt-1 text-muted">Your progress is saved. Try again, or head back to today’s game.</p>
      <div className="mt-6 flex justify-center gap-3">
        <Button variant="primary" onClick={() => retry()}>
          Try again
        </Button>
        <ButtonLink href="/">Today’s game</ButtonLink>
      </div>
    </div>
  );
}
