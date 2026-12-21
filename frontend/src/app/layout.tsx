import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/app-shell";

export const metadata: Metadata = {
  title: "LensLab — observation studio",
  description:
    "Upload a video, select an object, and read evidence-backed motion, growth, and colour science; explore cross-domain analysis modules and world models.",
  icons: {
    icon: [{ url: "/icon.png", type: "image/png", sizes: "180x180" }],
    apple: [{ url: "/icon.png", type: "image/png", sizes: "180x180" }],
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="min-h-screen">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
