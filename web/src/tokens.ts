// Design tokens — single source of truth for Sales Ops Research's visual language.
// tailwind.config.ts maps these into utility classes (bg-primary, p-md, ...).

export const colors = {
  primary: {
    DEFAULT: "#2563eb",
    dark: "#1d4ed8",
    light: "#3b82f6",
  },
  surface: "#ffffff",
  "surface-muted": "#f9fafb",
  text: "#1f2937",
  danger: "#dc2626",
} as const;

export const spacing = {
  xs: "0.25rem",
  sm: "0.5rem",
  md: "1rem",
  lg: "2rem",
  xl: "3rem",
} as const;

export const radius = {
  sm: "0.25rem",
  md: "0.5rem",
  lg: "1rem",
} as const;

export const fontFamily = {
  sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
} as const;
