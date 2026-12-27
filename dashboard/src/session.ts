import { createContext, use, useEffect, useState } from "react";
import { getJson } from "./api";
import { supabase } from "./supabase";

export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  email: string;
  can_approve_over_limit: boolean;
}

export interface SignedIn {
  handler: Handler;
  handlers: Handler[];
}

export const SignedInContext = createContext<SignedIn | undefined>(undefined);

export function useSignedIn(): SignedIn {
  const signedIn = use(SignedInContext);
  if (!signedIn) throw new Error("No handler is signed in");
  return signedIn;
}

export function useHandlerName(): (handlerId: string) => string {
  const { handlers } = useSignedIn();
  return (handlerId) =>
    handlers.find((handler) => handler.handler_id === handlerId)?.name ??
    handlerId;
}

/** The email of the account signed in, null for nobody, undefined until known. */
export function useAccount(): string | null | undefined {
  const [email, setEmail] = useState<string | null>();
  useEffect(() => {
    const { data } = supabase.auth.onAuthStateChange((_event, session) => {
      setEmail(session?.user.email ?? null);
    });
    return () => {
      data.subscription.unsubscribe();
    };
  }, []);
  return email;
}

export async function accessToken(): Promise<string> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? "";
}

export function listHandlers(): Promise<Handler[]> {
  return getJson<Handler[]>("/api/handlers");
}
