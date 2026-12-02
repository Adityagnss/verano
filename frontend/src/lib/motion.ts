/**
 * Motion timing shared by CSS and `motion/react`. The CSS custom properties live in
 * `src/app/globals.css` (`--ease-out`, `--duration-base`, ...; shortened under reduced motion);
 * these constants mirror them for JS-driven animation. Durations here are in seconds (motion's
 * unit); use `ms()` for the Web Animations API.
 *
 *   transition={{ duration: DURATION.base, ease: EASE_OUT }}
 */

/** Entrances and most UI: fast start, long soft landing. */
export const EASE_OUT = [0.23, 1, 0.32, 1] as const
/** Something already on screen moving to a new place. */
export const EASE_IN_OUT = [0.77, 0, 0.175, 1] as const
/** Drawers and sheets (iOS-like). */
export const EASE_DRAWER = [0.32, 0.72, 0, 1] as const

export const DURATION = {
  press: 0.14,
  fast: 0.16,
  base: 0.2,
  slow: 0.28,
  drawer: 0.32,
  /** The longest a reduced-motion opacity fade may take. */
  reduced: 0.12,
} as const

/** A cubic-bezier tuple as a CSS easing string (for element.animate). */
export function cssEase(ease: readonly [number, number, number, number]): string {
  return `cubic-bezier(${ease.join(",")})`
}

/** Seconds to milliseconds. */
export function ms(seconds: number): number {
  return Math.round(seconds * 1000)
}

/**
 * Success moment (test cases approved, run finished, better prompt proven): the check icon fades
 * in and settles from 0.9 to 1. Opacity only under reduced motion. Use on ONE icon, nothing else.
 */
export const SUCCESS_POP =
  "animate-in fade-in-0 motion-safe:zoom-in-90 duration-(--duration-base) ease-(--ease-out)"
