"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, type SessionInfo } from "@/lib/api";
type State = "loading" | "authenticated" | "anonymous" | "unavailable";
type Context = { state: State; session: SessionInfo | null; refresh: () => Promise<void>; setSession: (session: SessionInfo | null) => void };
const SessionContext = createContext<Context | null>(null);
export function SessionProvider({ children }: { children: ReactNode }) {
 const [state,setState] = useState<State>("loading"); const [session,setValue] = useState<SessionInfo | null>(null);
 const generation=useRef(0);
 const setSession = useCallback((value: SessionInfo | null) => { generation.current++; setValue(value); setState(value ? "authenticated" : "anonymous"); }, []);
 const refresh = useCallback(async () => { const current=++generation.current; try { const value=await api<SessionInfo>("/session"); if (current===generation.current) { setValue(value); setState("authenticated"); } } catch (error) { if(current===generation.current) { setValue(null); setState(error instanceof ApiError && error.status === 401 ? "anonymous" : "unavailable"); } } }, []);
 useEffect(() => { void refresh(); }, [refresh]);
 useEffect(() => { const expired=()=>setSession(null); window.addEventListener("intentlock:session-expired",expired); return ()=>window.removeEventListener("intentlock:session-expired",expired); }, [setSession]);
 return <SessionContext.Provider value={{state,session,refresh,setSession}}>{children}</SessionContext.Provider>;
}
export function useSession() { const value=useContext(SessionContext); if (!value) throw new Error("Session provider missing"); return value; }
