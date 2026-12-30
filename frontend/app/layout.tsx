import type { Metadata, Viewport } from "next";
import {
  Geist_Mono,
  Inter,
  Noto_Sans_Bengali,
  Noto_Sans_Devanagari,
  Noto_Sans_Gujarati,
  Noto_Sans_Gurmukhi,
  Noto_Sans_Kannada,
  Noto_Sans_Malayalam,
  Noto_Sans_Oriya,
  Noto_Sans_Tamil,
  Noto_Sans_Telugu,
  Plus_Jakarta_Sans,
} from "next/font/google";
import { ClerkProvider } from "@clerk/nextjs";
import type { ReactNode } from "react";

import { ThemeProvider } from "@/components/shell/ThemeProvider";
import { clerkAppearance } from "@/lib/clerk-appearance";
import { Toaster } from "@/components/ui/sonner";

import "./globals.css";

// Inter for reading and UI (optical sizes keep small text open); Plus Jakarta Sans for headings.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", axes: ["opsz"] });
const display = Plus_Jakarta_Sans({ subsets: ["latin"], variable: "--font-jakarta" });
const geistMono = Geist_Mono({ subsets: ["latin"], variable: "--font-geist-mono" });
// Each Indic font downloads only when a page has text in its script (unicode-range).
// next/font reads these options at build time, so each call spells them out.
const devanagari = Noto_Sans_Devanagari({
  subsets: ["devanagari"],
  variable: "--font-devanagari",
  preload: false,
});
const gujarati = Noto_Sans_Gujarati({
  subsets: ["gujarati"],
  variable: "--font-gujarati",
  preload: false,
});
const bengali = Noto_Sans_Bengali({
  subsets: ["bengali"],
  variable: "--font-bengali",
  preload: false,
});
const gurmukhi = Noto_Sans_Gurmukhi({
  subsets: ["gurmukhi"],
  variable: "--font-gurmukhi",
  preload: false,
});
const tamil = Noto_Sans_Tamil({ subsets: ["tamil"], variable: "--font-tamil", preload: false });
const telugu = Noto_Sans_Telugu({ subsets: ["telugu"], variable: "--font-telugu", preload: false });
const kannada = Noto_Sans_Kannada({
  subsets: ["kannada"],
  variable: "--font-kannada",
  preload: false,
});
const malayalam = Noto_Sans_Malayalam({
  subsets: ["malayalam"],
  variable: "--font-malayalam",
  preload: false,
});
const oriya = Noto_Sans_Oriya({ subsets: ["oriya"], variable: "--font-oriya", preload: false });

export const metadata: Metadata = {
  title: { default: "CoCall", template: "%s · CoCall" },
  description:
    "CoCall is an AI agent in your sales and client calls: it keeps a live multilingual Transcript, answers questions, and privately checks what's said against your Materials.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#faf5ea" },
    { media: "(prefers-color-scheme: dark)", color: "#1a1511" },
  ],
};

const fontVariables = [
  inter,
  display,
  geistMono,
  devanagari,
  gujarati,
  bengali,
  gurmukhi,
  tamil,
  telugu,
  kannada,
  malayalam,
  oriya,
]
  .map((font) => font.variable)
  .join(" ");

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // next-themes sets the theme class before React hydrates, so the html element differs.
    <html lang="en" className={fontVariables} suppressHydrationWarning>
      <body>
        {/* Keys come from NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY and CLERK_SECRET_KEY (see .env.example). */}
        <ClerkProvider
          signInUrl="/sign-in"
          signUpUrl="/sign-up"
          afterSignOutUrl="/sign-in"
          appearance={clerkAppearance}
        >
          <ThemeProvider>
            {children}
            {/* Top toasts (Corrections) sit just below the 57px top bar, clear of the account menu. */}
            <Toaster
              position="bottom-right"
              offset={{ top: 69, right: 24, bottom: 24, left: 24 }}
              mobileOffset={{ top: 65, right: 16, bottom: 16, left: 16 }}
            />
          </ThemeProvider>
        </ClerkProvider>
      </body>
    </html>
  );
}
