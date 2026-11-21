import Link from "next/link";
import type { ComponentProps, Ref } from "react";

type Variant = "primary" | "secondary" | "ghost";

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-blaze text-white shadow-[0_10px_30px_-10px_rgba(255,91,20,0.7)] hover:bg-blaze-soft active:translate-y-px disabled:bg-blaze/40 disabled:shadow-none",
  secondary: "border border-white/15 bg-white/[0.06] text-chalk hover:bg-white/10 active:translate-y-px",
  ghost: "text-muted hover:bg-white/5 hover:text-chalk",
};

const BASE =
  "inline-flex min-h-12 items-center justify-center gap-2 rounded-xl px-5 text-base font-bold transition-[background-color,color,transform] disabled:cursor-not-allowed";

export function Button({
  variant = "secondary",
  className = "",
  ref,
  ...rest
}: ComponentProps<"button"> & { variant?: Variant; ref?: Ref<HTMLButtonElement> }) {
  return <button ref={ref} type="button" className={`${BASE} ${VARIANTS[variant]} ${className}`} {...rest} />;
}

export function ButtonLink({
  variant = "secondary",
  className = "",
  ...rest
}: ComponentProps<typeof Link> & { variant?: Variant }) {
  return <Link className={`${BASE} ${VARIANTS[variant]} ${className}`} {...rest} />;
}

export function ErrorNote({
  message,
  onRetry,
  retryLabel = "Try again",
  className = "",
}: {
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm ${className}`}
    >
      <span className="text-chalk">{message}</span>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="min-h-11 rounded-lg bg-white/10 px-4 font-semibold text-chalk hover:bg-white/15"
        >
          {retryLabel}
        </button>
      ) : null}
    </div>
  );
}

export function Card({ className = "", ...rest }: ComponentProps<"div">) {
  return <div className={`rounded-2xl border border-line bg-navy/80 p-4 sm:p-5 ${className}`} {...rest} />;
}

export function SectionTitle({ children, id }: { children: React.ReactNode; id?: string }) {
  return (
    <h3 id={id} className="font-display text-lg font-bold tracking-wide text-muted uppercase">
      {children}
    </h3>
  );
}
