import type { CSSProperties } from "react";
import type { LucideIcon } from "lucide-react";

export interface IconProps {
  icon: LucideIcon;
  size?: string | number;
  strokeWidth?: number;
  className?: string;
  label?: string;
  style?: CSSProperties;
}

/**
 * Font-scale-aware wrapper around lucide-react icons.
 * Uses `em` sizing by default so icons scale cleanly with `--font-scale` (85%–130%).
 */
export function Icon({
  icon: LucideComponent,
  size = "1.143em",
  strokeWidth = 2,
  className,
  label,
  style,
}: IconProps) {
  const isDecorative = !label;
  return (
    <LucideComponent
      size={size}
      strokeWidth={strokeWidth}
      className={className}
      aria-hidden={isDecorative ? "true" : undefined}
      aria-label={label}
      role={label ? "img" : undefined}
      style={{ flexShrink: 0, display: "block", ...style }}
    />
  );
}
