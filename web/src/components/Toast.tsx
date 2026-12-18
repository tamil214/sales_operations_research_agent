import { useEffect } from "react";

export type ToastVariant = "success" | "error" | "info";

export interface ToastProps {
  message: string;
  variant?: ToastVariant;
  durationMs?: number;
  onDismiss?: () => void;
}

const variantClasses: Record<ToastVariant, string> = {
  success: "bg-green-600 text-white",
  error: "bg-red-600 text-white",
  info: "bg-primary text-white",
};

export function Toast({
  message,
  variant = "info",
  durationMs = 4000,
  onDismiss,
}: ToastProps) {
  useEffect(() => {
    if (!onDismiss || durationMs <= 0) {
      return;
    }
    const timer = setTimeout(onDismiss, durationMs);
    return () => clearTimeout(timer);
  }, [durationMs, onDismiss]);

  return (
    <div
      role={variant === "error" ? "alert" : "status"}
      className={`fixed bottom-4 right-4 z-50 rounded-md px-4 py-3 text-sm font-medium shadow-lg ${variantClasses[variant]}`}
    >
      {message}
    </div>
  );
}
