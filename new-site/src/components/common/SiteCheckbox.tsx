import React from 'react';
import { Check } from 'lucide-react';

interface SiteCheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  className?: string;
  'aria-label'?: string;
}

/** Единый чекбокс мини-приложения (одинаковый на iOS / Android / Windows). */
export const SiteCheckbox: React.FC<SiteCheckboxProps> = ({
  checked,
  onChange,
  disabled = false,
  className = '',
  'aria-label': ariaLabel,
}) => (
  <button
    type="button"
    role="checkbox"
    aria-checked={checked}
    aria-label={ariaLabel}
    disabled={disabled}
    onClick={() => {
      if (!disabled) onChange(!checked);
    }}
    className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px] border transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
      checked
        ? 'bg-inverse border-inverse text-on-inverse'
        : 'bg-transparent border-ov/30 text-transparent hover:border-ov/50'
    } ${className}`}
  >
    <Check size={11} strokeWidth={3} className={checked ? 'opacity-100' : 'opacity-0'} />
  </button>
);
