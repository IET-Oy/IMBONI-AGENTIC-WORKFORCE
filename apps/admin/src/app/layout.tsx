import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@ui/theme.css";
import { Providers } from "@ui/providers";

export const metadata: Metadata = {
  title: { default: "Imboni platform administration", template: "%s · Imboni platform" },
  robots: { index: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
