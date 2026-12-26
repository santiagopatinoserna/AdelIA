import { clsx, type ClassValue } from "clsx";

// Conditional classes, as shadcn/ui's `cn`, but without tailwind-merge: it cost
// 9.7 kB gzipped on the landing, Guardar and Preguntar (next build, December
// redesign) to settle one conflict, `px-1` against `px-3` on the disclaimer.
// So a component's own classes and the ones a call site passes must not set
// the same property; the call site adds margins and widths, the component
// keeps its look.
export function cn(...inputs: ClassValue[]) {
  return clsx(inputs);
}
