import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@ui/theme.css";
import { LookScript } from "@ui/look";
import { Providers } from "@ui/providers";
import { PageTint } from "@ui/tint";

export const metadata: Metadata = {
  title: { default: "Imboni platform administration", template: "%s · Imboni platform" },
  robots: { index: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" data-look="day" data-tint="pink" suppressHydrationWarning>
      <body>
        <LookScript />
        <PageTint />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
