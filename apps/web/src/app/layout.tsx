import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@ui/theme.css";
import { LookScript } from "@ui/look";
import { Providers } from "@ui/providers";
import { Scene } from "@ui/scene";

export const metadata: Metadata = {
  title: { default: "Imboni AI Workforce", template: "%s · Imboni" },
  description: "Create, manage and supervise your company's AI workforce.",
  robots: { index: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" data-look="day" suppressHydrationWarning>
      <body>
        <LookScript />
        <Scene />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
