import type { ReactNode } from "react";

export interface CardProps {
  title?: string;
  className?: string;
  children: ReactNode;
}

export function Card({ title, className = "", children }: CardProps) {
  return (
    <div className={`bg-surface rounded-lg shadow p-4 ${className}`}>
      {title ? <h3 className="text-lg font-semibold text-text mb-2">{title}</h3> : null}
      {children}
    </div>
  );
}
