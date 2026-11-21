import { ButtonLink } from "@/components/ui";

export default function NotFound() {
  return (
    <div className="py-16 text-center">
      <p className="font-display text-7xl font-black text-blaze uppercase">Out of bounds</p>
      <h1 className="mt-2 text-xl font-bold">That page isn’t on the field.</h1>
      <div className="mt-6 flex justify-center">
        <ButtonLink href="/" variant="primary">
          Back to today’s game
        </ButtonLink>
      </div>
    </div>
  );
}
