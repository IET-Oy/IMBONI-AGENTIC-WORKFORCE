import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@ui/theme.css";
import { LookScript } from "@ui/look";
import { Providers } from "@ui/providers";
import { PageTint } from "@ui/tint";

export const metadata: Metadata = {
  title: { default: "Imboni AI Workforce", template: "%s · Imboni" },
  description: "Create, manage and supervise your company's AI workforce.",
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
