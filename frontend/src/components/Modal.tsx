import {
  useEffect,
  useId,
  useRef,
  type MouseEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { OVERLAY_EXIT_MS, usePresence } from "../hooks/usePresence";
import { Icon } from "./Icon";
import "./Modal.css";

export type ModalSize = "sm" | "md" | "lg" | "xl";

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  headerActions?: ReactNode;
  footer?: ReactNode;
  size?: ModalSize;
  closeOnBackdrop?: boolean;
  ariaLabel?: string;
  children: ReactNode;
}

const modalStack: symbol[] = [];

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(", ");

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(
    container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
  ).filter((el) => {
    if (el.hasAttribute("disabled")) return false;
    const style = window.getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden";
  });
}

export function Modal({
  open,
  onClose,
  title,
  headerActions,
  footer,
  size = "md",
  closeOnBackdrop = true,
  ariaLabel,
  children,
}: ModalProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const onCloseRef = useRef(onClose);
  const tokenRef = useRef<symbol | null>(null);
  const { rendered, phase } = usePresence(open, OVERLAY_EXIT_MS);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!open) return;

    const token = Symbol("modal");
    tokenRef.current = token;
    modalStack.push(token);

    const previouslyFocused =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const focusTimer = window.setTimeout(() => {
      const dialog = dialogRef.current;
      if (!dialog) return;
      if (dialog.contains(document.activeElement)) return;
      dialog.focus({ preventScroll: true });
    }, 0);

    function handleKeyDown(event: KeyboardEvent) {
      if (modalStack[modalStack.length - 1] !== token) {
        return;
      }

      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onCloseRef.current();
        return;
      }

      if (event.key === "Tab") {
        const dialog = dialogRef.current;
        if (!dialog) return;
        const focusable = getFocusableElements(dialog);
        if (focusable.length === 0) {
          event.preventDefault();
          dialog.focus({ preventScroll: true });
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        const active = document.activeElement;

        if (event.shiftKey) {
          if (active === first || active === dialog || !dialog.contains(active)) {
            event.preventDefault();
            last.focus();
          }
        } else if (active === last || !dialog.contains(active)) {
          event.preventDefault();
          first.focus();
        }
      }
    }

    window.addEventListener("keydown", handleKeyDown, true);

    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", handleKeyDown, true);
      const idx = modalStack.indexOf(token);
      if (idx !== -1) {
        modalStack.splice(idx, 1);
      }
      tokenRef.current = null;
      if (previouslyFocused && previouslyFocused.isConnected) {
        previouslyFocused.focus({ preventScroll: true });
      }
    };
  }, [open]);

  if (!rendered) {
    return null;
  }

  const isExiting = !open || phase === "exiting";

  function handleBackdropClick(event: MouseEvent<HTMLDivElement>) {
    if (!open || !closeOnBackdrop) return;
    if (event.target !== event.currentTarget) return;
    const token = tokenRef.current;
    if (token && modalStack[modalStack.length - 1] !== token) return;
    onClose();
  }

  const overlayClass = [
    "modal-overlay",
    phase === "open" && open ? "modal-overlay--open" : "",
    isExiting ? "modal-overlay--exiting" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const dialogClass = [
    "modal-dialog",
    `modal-dialog--${size}`,
    phase === "open" && open ? "modal-dialog--open" : "",
    isExiting ? "modal-dialog--exiting" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return createPortal(
    <div
      className={overlayClass}
      role="presentation"
      aria-hidden={isExiting ? "true" : undefined}
      onMouseDown={handleBackdropClick}
    >
      <div
        ref={dialogRef}
        className={dialogClass}
        role="dialog"
        aria-modal={isExiting ? undefined : "true"}
        aria-label={ariaLabel}
        aria-labelledby={ariaLabel ? undefined : titleId}
        tabIndex={-1}
      >
        <header className="modal-dialog__header">
          <h2 id={titleId} className="modal-dialog__title">
            {title}
          </h2>
          <div className="modal-dialog__header-right">
            {headerActions}
            <button
              type="button"
              className="modal-dialog__close"
              onClick={onClose}
              aria-label="Close dialog"
              disabled={isExiting}
            >
              <Icon icon={X} size="1.15em" />
            </button>
          </div>
        </header>

        <div className="modal-dialog__body">{children}</div>

        {footer !== undefined && footer !== null && (
          <footer className="modal-dialog__footer">{footer}</footer>
        )}
      </div>
    </div>,
    document.body
  );
}
