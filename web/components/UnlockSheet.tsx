"use client";

import { useState, type FormEvent } from "react";
import { useAuth } from "@/lib/auth";

/** Asks for the account password every time. Firebase checks it, and the rules refuse the command without it. */
export function UnlockSheet({ openS, onClose, onUnlock }: { openS: number; onClose: () => void; onUnlock: () => void }) {
  const { user, confirmPassword } = useAuth();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await confirmPassword(password);
      onUnlock();
      onClose();
    } catch (err) {
      const code = (err as { code?: string }).code ?? "";
      setError(code === "auth/too-many-requests" ? "Too many tries. Wait a few minutes, then try again."
        : code === "auth/network-request-failed" ? "No internet connection. The door stayed locked."
        : /wrong-password|invalid-credential|invalid-login-credentials/.test(code) ? "Wrong password. The door stayed locked."
        : "Could not check the password. The door stayed locked.");
      setPassword("");
      setBusy(false);
    }
  }

  return (
    <div className="scrim" onClick={busy ? undefined : onClose}>
      <form className="sheet" role="dialog" aria-label="Unlock front door" onSubmit={submit} onClick={(e) => e.stopPropagation()}>
        <div className="grab" />
        <div style={{ fontSize: 20, fontWeight: 700 }}>Unlock the front door?</div>
        <div className="muted" style={{ fontSize: 14, marginTop: -8 }}>It opens for {openS} seconds, then locks again. This is recorded in the door log.</div>
        <input type="email" autoComplete="username" value={user?.email ?? ""} readOnly hidden />
        <label className="field">
          Your account password
          <input type="password" required autoFocus autoComplete="current-password" value={password} aria-invalid={!!error} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <div role="alert" style={{ color: "#FF8A84", fontSize: 14, marginTop: -8 }}>{error}</div>}
        <button type="submit" className="btn btn-light btn-block" disabled={busy || !password}>{busy && <span className="spin" />}{busy ? "Checking…" : "Unlock"}</button>
        <button type="button" className="btn btn-block" disabled={busy} onClick={onClose}>Cancel</button>
      </form>
    </div>
  );
}
