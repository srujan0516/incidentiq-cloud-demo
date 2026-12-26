import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "IncidentIQ — AI-Powered Incident Response",
    template: "%s | IncidentIQ",
  },
  description:
    "AI-powered incident response and root cause analysis platform. " +
    "Detect, investigate, and resolve production incidents with RAG-powered intelligence.",
  keywords: ["incident response", "root cause analysis", "AIOps", "RAG", "LLM", "SRE"],
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="antialiased min-h-screen flex flex-col">
        <div className="flex-1 w-full">{children}</div>
      </body>
    </html>
  );
}
