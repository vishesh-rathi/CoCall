import type { ClerkProvider } from "@clerk/nextjs";
import type { ComponentProps } from "react";

/**
 * Clerk's own screens (the account dashboard, and any prompt to confirm it's you) in CoCall's
 * colours. The variables point at our theme tokens, so they follow light and dark mode.
 */
export const clerkAppearance: ComponentProps<typeof ClerkProvider>["appearance"] = {
  cssLayerName: "clerk",
  variables: {
    // Clerk draws its links and active tabs in this colour, on cream and on muted fills alike.
    colorPrimary: "var(--brand-ink)",
    colorPrimaryForeground: "var(--brand-foreground)",
    colorDanger: "var(--destructive)",
    colorSuccess: "var(--success)",
    colorWarning: "var(--warning)",
    colorNeutral: "var(--foreground)",
    colorForeground: "var(--foreground)",
    colorMuted: "var(--muted)",
    colorMutedForeground: "var(--muted-foreground)",
    colorBackground: "var(--card)",
    colorInput: "var(--background)",
    colorInputForeground: "var(--foreground)",
    colorBorder: "var(--border)",
    colorRing: "var(--ring)",
    colorShadow: "var(--shadow-ink)",
    colorModalBackdrop: "color-mix(in oklch, var(--shadow-ink) 45%, transparent)",
    fontFamily: "var(--font-geist), system-ui, sans-serif",
    fontSize: "0.9375rem",
    borderRadius: "0.625rem",
  },
  userProfile: {
    elements: {
      rootBox: "w-full",
      cardBox: "w-full max-w-none rounded-2xl border-0 shadow-[var(--shadow-raised)]",
      navbar: "bg-faint border-r border-border",
      scrollBox: "rounded-none",
      badge: "bg-muted text-muted-foreground shadow-[inset_0_0_0_1px_var(--border)]",
    },
  },
};
