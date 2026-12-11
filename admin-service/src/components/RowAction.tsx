import type { ComponentType, MouseEventHandler } from "react";

type IconType = ComponentType<{ size?: number; "aria-hidden"?: boolean }>;

export const RowAction = ({
  label,
  icon: Icon,
  onClick,
  disabled,
  danger,
  badge,
  title,
}: {
  label: string;
  icon: IconType;
  onClick: MouseEventHandler<HTMLButtonElement>;
  disabled?: boolean;
  danger?: boolean;
  badge?: string | number;
  title?: string;
}) => (
  <button
    type="button"
    className={`icon-button row-action${danger ? " icon-button--danger" : ""}`}
    title={title ?? label}
    aria-label={label}
    onClick={onClick}
    disabled={disabled}
  >
    <Icon size={16} aria-hidden />
    {badge !== undefined && <span className="row-action__badge">{badge}</span>}
  </button>
);
