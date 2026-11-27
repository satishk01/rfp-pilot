import { useState } from "react";
import { useAuth } from "../auth/AuthContext";

export default function LoginPage() {
  const { login } = useAuth();
  const [key, setKey] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      await login(key.trim());
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="shell" style={{ alignItems: "center", justifyContent: "center" }}>
      <div className="card" style={{ width: 380 }}>
        <div className="brand" style={{ color: "var(--ink)" }}>
          RFPilot<span style={{ color: "var(--muted)" }}>AI RFP / RFI RESPONSE PLATFORM</span>
        </div>
        <p className="sub">Enter your API key. Format determines your team and role
          (<span className="mono">key:role:tenant</span> configured server-side).</p>
        <form onSubmit={submit}>
          <label>API Key</label>
          <input value={key} onChange={(e) => setKey(e.target.value)}
                 placeholder="e.g. dev-key" autoFocus />
          {err && <div className="error">{err}</div>}
          <button style={{ width: "100%", marginTop: 14 }} disabled={busy || !key.trim()}>
            {busy ? "Checking…" : "Sign in"}
          </button>
        </form>
        <p className="muted" style={{ fontSize: 12, marginTop: 14 }}>
          Default dev key: <span className="mono">dev-key</span> (admin, tenant "default").
        </p>
      </div>
    </div>
  );
}
