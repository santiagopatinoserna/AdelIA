import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

// The buttons of the app, as variants (shadcn/ui's model, copied here, not a
// dependency). The look itself stays in globals.css (`.ad-btn-*`), where the
// contrast of every pair is checked (scripts/check-contrast.mjs) and where the
// e2e suite reads the class names; this only names the combinations, so a
// screen says `variant="quiet" size="icon"` instead of repeating class lists.
//
//   primary  the one action of a screen (pine)
//   accent   discovering (honey), used sparingly
//   ghost    a second action, with its outline
//   quiet    an icon or a word that does not compete: no box until touched
//   danger   the emergency call only
//
// Sizes: `md` is the 44 px floor of every control, `lg` the 52 px of the one
// action under the thumb, `icon` a 44 px square.
export const buttonVariants = cva("ad-btn", {
  variants: {
    variant: {
      primary: "ad-btn-primary",
      accent: "ad-btn-accent",
      ghost: "ad-btn-ghost",
      quiet: "ad-btn-quiet",
      danger: "ad-btn-danger",
    },
    size: {
      md: "",
      lg: "ad-btn-lg",
      icon: "ad-btn-icon",
    },
  },
  defaultVariants: { variant: "ghost", size: "md" },
});

export type ButtonVariants = VariantProps<typeof buttonVariants>;

export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & ButtonVariants
>(function Button({ className, variant, size, type = "button", ...props }, ref) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  );
});
