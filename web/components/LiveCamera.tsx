"use client";

import { useEffect, useState } from "react";
import { askForCamera, useCameraLive } from "@/lib/home";
import { IPlay } from "./Icons";

const ANSWER_MS = 15_000;
/** Only a page inside the home may open: the hub's address on the local network. */
const HOME_URL = /^http:\/\/(192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[a-z0-9-]+\.local)(:\d+)?\//i;

type Step = "idle" | "asking" | "ready" | "opened" | "silent" | "offline" | "expired" | "failed";

const TEXT: Record<Exclude<Step, "asking" | "ready">, string> = {
  idle: "The video comes straight from the hub to your phone. It is not recorded.",
  opened: "Opened in a new page. Nothing there? Check that this phone is on the home Wi-Fi.",
  silent: "The hub didn't answer. Check that it is on, then try again.",
  offline: "The camera is not connected right now. Check its power.",
  expired: "The link expired. Ask for a new one.",
  failed: "Could not ask the hub. Check your connection.",
};

/** The app is https and the hub's page is http, so the video can't play in here: the hub gives a one-time link to its own page. */
export function LiveCamera({ hubOnline }: { hubOnline: boolean }) {
  const { data } = useCameraLive();
  const [ask, setAsk] = useState<string | null>(null);
  const [step, setStep] = useState<Step>("idle");
  const [url, setUrl] = useState("");

  useEffect(() => {
    if (step !== "asking" || !ask || data?.reply?.ask !== ask) return;
    if (data.reply.error || !HOME_URL.test(data.reply.url ?? "")) return setStep(data.reply.error === "camera_offline" ? "offline" : "silent");
    setUrl(data.reply.url!);
    setStep("ready");
  }, [data, ask, step]);
  useEffect(() => {
    if (step !== "asking" && step !== "ready") return;
    const t = setTimeout(() => setStep(step === "asking" ? "silent" : "expired"), step === "asking" ? ANSWER_MS : (data?.reply?.secs ?? 60) * 1000);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, ask]);

  async function start() {
    const id = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
    setAsk(id);
    setStep("asking");
    try {
      await askForCamera(id);
    } catch {
      setStep("failed");
    }
  }

  return (
    <section>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 10 }}>
        <h2 className="h-label" style={{ margin: 0 }}>Front door camera</h2>
        <span className="chip">Works only on the home Wi-Fi</span>
      </div>
      <div className="cam" style={{ padding: 16, textAlign: "center" }} aria-live="polite">
        {step === "asking" ? <><span className="spin" /><span>Asking the hub for the video…</span></>
          : step === "ready" ? (
            <>
              <a className="btn btn-light" href={url} target="_blank" rel="noreferrer" onClick={() => setStep("opened")}><IPlay size={18} />Open live view</a>
              <span>The link works once, for the next minute.</span>
            </>
          ) : (
            <>
              <button type="button" className="btn btn-light" disabled={!hubOnline} onClick={start}><IPlay size={18} />{step === "idle" ? "Watch live" : "Watch again"}</button>
              <span>{hubOnline ? TEXT[step] : "The hub is not reporting, so there is no video now."}</span>
            </>
          )}
      </div>
    </section>
  );
}
