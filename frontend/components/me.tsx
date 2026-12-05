"use client";
import { createContext, useContext } from "react";

export type Me = {
  id: string; email: string; full_name: string; role: string;
  first_name?: string | null; last_name?: string | null; account_type?: "individual" | "company";
  company_name?: string | null; country?: string | null; is_superadmin?: boolean; email_verified?: boolean;
  organization: { id: string; name: string; timezone: string; automation_paused: boolean } };
export const MeCtx = createContext<{ me: Me | null; refreshMe: () => void }>({ me: null, refreshMe: () => {} });
export const useMe = () => useContext(MeCtx);
export const useTz = () => useContext(MeCtx).me?.organization.timezone || "Asia/Riyadh";
