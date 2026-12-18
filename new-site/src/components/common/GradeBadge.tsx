import React from 'react';
import { motion } from 'motion/react';
import { getGradeBadgeStyle } from '../../utils/gradeCalculations';

interface GradeBadgeProps {
  value: string;
  size?: 'sm' | 'md' | 'lg';
  interactive?: boolean;
  onClick?: () => void;
  className?: string;
}

export const GradeBadge: React.FC<GradeBadgeProps> = ({
  value,
  size = 'md',
  interactive = false,
  onClick,
  className = '',
}) => {
  const styles = getGradeBadgeStyle(value);

  const sizeClasses = {
    sm: 'h-6 min-w-6 text-[11px] px-1.5 rounded-md',
    md: 'h-7 min-w-7 text-xs px-2 rounded-lg font-medium',
    lg: 'h-9 min-w-9 text-sm px-3 rounded-xl font-semibold',
  }[size];

  if (interactive) {
    return (
      <motion.button
        type="button"
        whileTap={{ scale: 0.94 }}
        onClick={onClick}
        className={`inline-flex items-center justify-center border font-mono tabular-nums leading-none select-none cursor-pointer transition-colors ${styles.bg} ${styles.text} ${styles.border} ${sizeClasses} ${className}`}
      >
        {value || '·'}
      </motion.button>
    );
  }

  return (
    <span
      className={`inline-flex items-center justify-center border font-mono tabular-nums leading-none select-none ${styles.bg} ${styles.text} ${styles.border} ${sizeClasses} ${className}`}
    >
      {value || '·'}
    </span>
  );
};
