"use client";
import { createContext, useContext } from "react";

export type Me = { id: string; email: string; full_name: string; role: string; organization: { id: string; name: string; timezone: string; automation_paused: boolean } };
export const MeCtx = createContext<{ me: Me | null; refreshMe: () => void }>({ me: null, refreshMe: () => {} });
export const useMe = () => useContext(MeCtx);
export const useTz = () => useContext(MeCtx).me?.organization.timezone || "Asia/Riyadh";
