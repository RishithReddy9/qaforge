import "./globals.css";
import type { Metadata, Viewport } from "next";
import AppShell from "./components/AppShell";
import { AuthProvider } from "./lib/auth";
import { THEME_BOOT, ThemeProvider } from "./lib/theme";

export const metadata: Metadata = {
  title: "QAForge",
  description: "Agentic AI platform for software testers",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: THEME_BOOT }} /></head>
      <body>
        <ThemeProvider>
          <AuthProvider>
            <AppShell>{children}</AppShell>
          </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
