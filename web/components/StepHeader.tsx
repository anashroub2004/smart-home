import Link from "next/link";
import { IBack } from "./Icons";

/** Title, back and progress of a step-by-step screen. No `onBack` = back leaves to Settings. */
export function StepHeader({ title, steps, step, onBack }: { title: string; steps: string[]; step: number; onBack?: () => void }) {
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        {onBack
          ? <button type="button" className="icon-btn" aria-label="Previous step" onClick={onBack}><IBack size={20} /></button>
          : <Link href="/settings" className="icon-btn" aria-label="Back to settings"><IBack size={20} /></Link>}
        <h1 style={{ margin: 0, fontSize: 26, fontWeight: 700 }}>{title}</h1>
      </div>
      <div>
        <div className="muted" style={{ fontSize: 13, marginBottom: 8 }}>Step {step + 1} of {steps.length} · {steps[step]}</div>
        <div className="ad-steps" aria-hidden="true">{steps.map((s, i) => <i key={s} className={i <= step ? "on" : ""} />)}</div>
      </div>
    </>
  );
}
