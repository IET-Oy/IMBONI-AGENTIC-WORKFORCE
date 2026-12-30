import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@ui/theme.css";
import { LookScript } from "@ui/look";
import { Providers } from "@ui/providers";

export const metadata: Metadata = {
  title: { default: "Imboni AI Workforce", template: "%s · Imboni" },
  description: "Create, manage and supervise your company's AI workforce.",
  robots: { index: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" data-look="evening" suppressHydrationWarning>
      <body>
        <LookScript />
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
