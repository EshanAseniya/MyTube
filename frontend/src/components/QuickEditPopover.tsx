import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { SiblingOrderControls } from "../types/models";
import "./QuickEditPopover.css";

export interface PopoverAnchor {
  x: number;
  y: number;
}

export interface QuickEditRenameConfig {
  currentValue: string;
  originalName: string;
  isCustom: boolean;
  onSave: (nextName: string) => void | Promise<void>;
  onReset: () => void | Promise<void>;
}

export interface QuickEditCoverConfig {
  hasPinnedCover: boolean;
  onResetCover: () => void | Promise<void>;
}

export interface QuickEditActionItem {
  label: string;
  disabled?: boolean;
  onSelect: () => void | Promise<void>;
}

interface QuickEditPopoverProps {
  title: string;
  subtitle?: string;
  anchor: PopoverAnchor;
  rename?: QuickEditRenameConfig;
  order?: SiblingOrderControls;
  cover?: QuickEditCoverConfig;
  actions?: QuickEditActionItem[];
  onClose: () => void;
}

const VIEWPORT_MARGIN = 12;

export function QuickEditPopover({
  title,
  subtitle,
  anchor,
  rename,
  order,
  cover,
  actions,
  onClose,
}: QuickEditPopoverProps) {
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const nameInputRef = useRef<HTMLInputElement | null>(null);
  const [nameDraft, setNameDraft] = useState(rename?.currentValue ?? "");
  const [positionDraft, setPositionDraft] = useState(
    order ? String(order.index + 1) : "1"
  );
  const [busy, setBusy] = useState(false);
  const [coords, setCoords] = useState<{ left: number; top: number }>({
    left: anchor.x,
    top: anchor.y,
  });

  useEffect(() => {
    setNameDraft(rename?.currentValue ?? "");
  }, [rename?.currentValue]);

  useEffect(() => {
    if (order) {
      setPositionDraft(String(order.index + 1));
    }
  }, [order?.index]);

  useLayoutEffect(() => {
    const el = popoverRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const maxLeft = Math.max(
      VIEWPORT_MARGIN,
      window.innerWidth - rect.width - VIEWPORT_MARGIN
    );
    const maxTop = Math.max(
      VIEWPORT_MARGIN,
      window.innerHeight - rect.height - VIEWPORT_MARGIN
    );
    setCoords({
      left: Math.min(Math.max(VIEWPORT_MARGIN, anchor.x), maxLeft),
      top: Math.min(Math.max(VIEWPORT_MARGIN, anchor.y), maxTop),
    });
  }, [anchor.x, anchor.y, rename?.isCustom, cover?.hasPinnedCover]);

  useEffect(() => {
    if (rename && nameInputRef.current) {
      nameInputRef.current.focus();
      nameInputRef.current.select();
    } else if (popoverRef.current) {
      popoverRef.current.focus();
    }
  }, [Boolean(rename)]);

  useEffect(() => {
    function handleMouseDown(event: MouseEvent) {
      if (
        popoverRef.current &&
        !popoverRef.current.contains(event.target as Node)
      ) {
        onClose();
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        onClose();
      }
    }
    function handleResize() {
      onClose();
    }
    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", handleResize);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", handleResize);
    };
  }, [onClose]);

  async function runAction(
    fn: () => void | Promise<void>,
    closeAfter = true
  ) {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
      if (closeAfter) {
        onClose();
      }
    } finally {
      setBusy(false);
    }
  }

  function handleSaveName(event: React.FormEvent) {
    event.preventDefault();
    if (!rename) return;
    const trimmed = nameDraft.trim();
    if (!trimmed) {
      void runAction(() => rename.onReset(), true);
      return;
    }
    if (trimmed === rename.currentValue) {
      onClose();
      return;
    }
    void runAction(() => rename.onSave(trimmed), true);
  }

  function handleApplyPosition(event: React.FormEvent) {
    event.preventDefault();
    if (!order || order.total <= 1) return;
    const parsed = Number.parseInt(positionDraft, 10);
    if (!Number.isFinite(parsed)) return;
    const clamped = Math.min(Math.max(1, parsed), order.total);
    setPositionDraft(String(clamped));
    if (clamped - 1 === order.index) {
      onClose();
      return;
    }
    void runAction(() => order.onSetPosition(clamped), true);
  }

  const content = (
    <div
      ref={popoverRef}
      className="quick-edit-popover"
      style={{ left: `${coords.left}px`, top: `${coords.top}px` }}
      role="dialog"
      aria-label={title}
      tabIndex={-1}
      onClick={(event) => event.stopPropagation()}
      onContextMenu={(event) => {
        event.preventDefault();
        event.stopPropagation();
      }}
    >
      <div className="quick-edit-popover__header">
        <div className="quick-edit-popover__titles">
          <div className="quick-edit-popover__title">{title}</div>
          {subtitle && (
            <div className="quick-edit-popover__subtitle" title={subtitle}>
              {subtitle}
            </div>
          )}
        </div>
        <button
          type="button"
          className="quick-edit-popover__close"
          onClick={onClose}
          aria-label="Close quick edit menu"
        >
          ×
        </button>
      </div>

      {rename && (
        <form
          className="quick-edit-popover__section"
          onSubmit={handleSaveName}
        >
          <label className="quick-edit-popover__label">
            Display name
            <input
              ref={nameInputRef}
              type="text"
              className="quick-edit-popover__input"
              value={nameDraft}
              onChange={(event) => setNameDraft(event.target.value)}
              placeholder={rename.originalName}
              disabled={busy}
            />
          </label>
          <div className="quick-edit-popover__row">
            <button
              type="submit"
              className="btn btn--primary btn--sm quick-edit-popover__grow"
              disabled={busy}
            >
              Save name
            </button>
            {rename.isCustom && (
              <button
                type="button"
                className="btn btn--secondary btn--sm"
                disabled={busy}
                onClick={() => void runAction(() => rename.onReset(), true)}
              >
                Reset to folder name
              </button>
            )}
          </div>
        </form>
      )}

      {order && (
        <div className="quick-edit-popover__section">
          <div className="quick-edit-popover__section-head">
            <span className="quick-edit-popover__label-text">
              Order ({order.index + 1} of {order.total})
            </span>
            {order.sortOrder !== null && (
              <span className="quick-edit-popover__manual-pill">Manual</span>
            )}
          </div>
          <div className="quick-edit-popover__row">
            <button
              type="button"
              className="btn btn--secondary btn--sm quick-edit-popover__grow"
              disabled={busy || order.index <= 0}
              onClick={() => void runAction(() => order.onMoveUp(), false)}
            >
              ↑ Move Up
            </button>
            <button
              type="button"
              className="btn btn--secondary btn--sm quick-edit-popover__grow"
              disabled={busy || order.index >= order.total - 1}
              onClick={() => void runAction(() => order.onMoveDown(), false)}
            >
              ↓ Move Down
            </button>
          </div>
          {order.total > 1 && (
            <form
              className="quick-edit-popover__row"
              onSubmit={handleApplyPosition}
            >
              <label className="quick-edit-popover__pos-label">
                Position
                <input
                  type="number"
                  className="quick-edit-popover__pos-input"
                  min={1}
                  max={order.total}
                  value={positionDraft}
                  onChange={(event) => setPositionDraft(event.target.value)}
                  disabled={busy}
                />
              </label>
              <button
                type="submit"
                className="btn btn--secondary btn--sm"
                disabled={busy}
              >
                Move
              </button>
            </form>
          )}
          {(order.sortOrder !== null || order.hasAnyManualOrder) && (
            <div className="quick-edit-popover__row">
              {order.sortOrder !== null && (
                <button
                  type="button"
                  className="quick-edit-popover__link-btn"
                  disabled={busy}
                  onClick={() => void runAction(() => order.onResetAuto(), true)}
                >
                  Reset to Auto
                </button>
              )}
              {order.hasAnyManualOrder && (
                <button
                  type="button"
                  className="quick-edit-popover__link-btn"
                  disabled={busy}
                  onClick={() =>
                    void runAction(() => order.onResetAllAuto(), true)
                  }
                >
                  Reset all to Auto
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {cover?.hasPinnedCover && (
        <div className="quick-edit-popover__section">
          <button
            type="button"
            className="btn btn--secondary btn--sm quick-edit-popover__full"
            disabled={busy}
            onClick={() => void runAction(() => cover.onResetCover(), true)}
          >
            Reset cover
          </button>
        </div>
      )}

      {actions && actions.length > 0 && (
        <div className="quick-edit-popover__section quick-edit-popover__actions">
          {actions.map((action) => (
            <button
              key={action.label}
              type="button"
              className="quick-edit-popover__action-item"
              disabled={busy || action.disabled}
              onClick={() => void runAction(() => action.onSelect(), true)}
            >
              {action.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );

  return createPortal(content, document.body);
}
