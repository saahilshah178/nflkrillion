"use client";

import { use, type ReactNode } from "react";
import { browser } from "react-dom";

/**
 * Renders its children only in the browser. During prerendering it suspends
 * to the nearest <Suspense>, whose fallback becomes the static HTML, so the
 * children may read localStorage and the clock in their first render.
 */
export function ClientOnly({ children, reason }: { children: ReactNode; reason: string }) {
  use(browser(reason));
  return children;
}
