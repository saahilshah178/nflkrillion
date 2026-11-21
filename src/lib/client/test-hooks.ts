/**
 * Test-only hooks, honoured only in mock-API builds (NEXT_PUBLIC_MOCK_API=1).
 *   ?clock=N   shorten the play clock to N seconds
 */
export function clockOverride(): number | null {
  if (process.env.NEXT_PUBLIC_MOCK_API !== "1") return null;
  const v = Number(new URLSearchParams(window.location.search).get("clock"));
  return Number.isFinite(v) && v > 0 ? v : null;
}
