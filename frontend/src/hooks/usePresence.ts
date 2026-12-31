import { useEffect, useRef, useState } from "react";

export type PresencePhase = "entering" | "open" | "exiting";

export interface PresenceState {
  rendered: boolean;
  phase: PresencePhase;
}

export const OVERLAY_EXIT_MS = 120;

export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  if (document.documentElement.dataset.reduceMotion === "true") {
    return true;
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Keeps an overlay mounted for `exitMs` after `open` flips to false so exit
 * transitions play smoothly, while skipping timers under reduced motion.
 */
export function usePresence(
  open: boolean,
  exitMs = OVERLAY_EXIT_MS
): PresenceState {
  const [rendered, setRendered] = useState(open);
  const [phase, setPhase] = useState<PresencePhase>(
    open ? "entering" : "exiting"
  );
  const renderedRef = useRef(open);
  const exitTimerRef = useRef<number | null>(null);
  const raf1Ref = useRef<number | null>(null);
  const raf2Ref = useRef<number | null>(null);

  useEffect(() => {
    const clearScheduled = () => {
      if (exitTimerRef.current !== null) {
        window.clearTimeout(exitTimerRef.current);
        exitTimerRef.current = null;
      }
      if (raf1Ref.current !== null) {
        window.cancelAnimationFrame(raf1Ref.current);
        raf1Ref.current = null;
      }
      if (raf2Ref.current !== null) {
        window.cancelAnimationFrame(raf2Ref.current);
        raf2Ref.current = null;
      }
    };

    clearScheduled();

    if (open) {
      renderedRef.current = true;
      setRendered(true);
      if (prefersReducedMotion()) {
        setPhase("open");
      } else {
        setPhase((prev) => (prev === "open" ? "open" : "entering"));
        raf1Ref.current = window.requestAnimationFrame(() => {
          raf1Ref.current = null;
          raf2Ref.current = window.requestAnimationFrame(() => {
            raf2Ref.current = null;
            setPhase("open");
          });
        });
      }
    } else if (renderedRef.current) {
      if (prefersReducedMotion() || exitMs <= 0) {
        renderedRef.current = false;
        setRendered(false);
        setPhase("exiting");
      } else {
        setPhase("exiting");
        exitTimerRef.current = window.setTimeout(() => {
          exitTimerRef.current = null;
          renderedRef.current = false;
          setRendered(false);
        }, exitMs);
      }
    }

    return clearScheduled;
  }, [open, exitMs]);

  return { rendered, phase };
}
