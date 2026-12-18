import type { Config } from "tailwindcss";

import { colors, fontFamily, radius, spacing } from "./src/tokens";

// Design tokens live in src/tokens.ts — this config only maps them
// into Tailwind's theme so utilities like `bg-primary` resolve.
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors,
      spacing,
      borderRadius: radius,
      fontFamily,
    },
  },
  plugins: [],
} satisfies Config;
