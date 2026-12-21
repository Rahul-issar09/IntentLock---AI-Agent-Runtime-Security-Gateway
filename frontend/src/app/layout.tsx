import "./style.css";
import type { ReactNode } from "react";
import { SessionProvider } from "@/components/session";
export const metadata = { title: "IntentLock", description: "AI agent runtime security" };
export default function Layout({ children }: { children: ReactNode }) { return <html lang="en"><body><SessionProvider>{children}</SessionProvider></body></html>; }
