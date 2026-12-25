"use client";

import {
  EmailAuthProvider,
  onAuthStateChanged,
  reauthenticateWithCredential,
  signInWithEmailAndPassword,
  signOut as fbSignOut,
  type User,
} from "firebase/auth";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { fbAuth } from "./firebase";

interface AuthCtx {
  user: User | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  /** Checks the password of the signed-in account again; throws when it is wrong. */
  confirmPassword: (password: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const Ctx = createContext<AuthCtx | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(
    () =>
      onAuthStateChanged(fbAuth(), (u) => {
        setUser(u);
        setLoading(false);
      }),
    [],
  );

  const value: AuthCtx = {
    user,
    loading,
    signIn: async (email, password) => {
      await signInWithEmailAndPassword(fbAuth(), email, password);
    },
    confirmPassword: async (password) => {
      const u = fbAuth().currentUser;
      if (!u?.email) throw new Error("not signed in");
      await reauthenticateWithCredential(u, EmailAuthProvider.credential(u.email, password));
    },
    signOut: () => fbSignOut(fbAuth()),
  };

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth must be used inside <AuthProvider>");
  return c;
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  if (loading || !user) {
    return (
      <div style={{ minHeight: "100dvh", display: "grid", placeItems: "center", color: "#9BA1AA", fontSize: 14 }}>
        Loading…
      </div>
    );
  }
  return <>{children}</>;
}
