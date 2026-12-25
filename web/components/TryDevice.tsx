"use client";

import { useEffect, useRef, useState } from "react";
import type { DeviceConfig } from "@/lib/contract";
import { sendCommand, useDeviceCommand, useHomeState } from "@/lib/home";
import { isMonitorOnly, wattsText } from "@/lib/view";
import { DeviceIcon } from "./DeviceIcon";
import { IGeneric } from "./Icons";

const RETRY_MS = 5_000;
const RETRIES = 8; // the hub's command service reads /config every 30 s: until then it doesn't know the device

type Phase = "sending" | "ask" | "switch" | "failed" | "check" | "checkSwitch";

/** Switches a device that was just added on, asks whether it worked, and helps when it didn't. */
export function TryDevice({ id, device, checks, switchChecks, onWorks, onWiring, onRemove }: {
  id: string;
  device: DeviceConfig;
  checks: string[];
  switchChecks: string[];
  onWorks: () => void;
  onWiring: () => void;
  onRemove: () => void;
}) {
  const monitor = isMonitorOnly(device);
  const { data: home } = useHomeState();
  const state = home?.devices?.[id];
  const [phase, setPhase] = useState<Phase>(monitor ? "ask" : "sending");
  const [error, setError] = useState("");
  const switchedAt = useRef<number | undefined>(undefined);
  const retries = useRef(0);
  const isOn = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const steps = device.caps.level?.steps;
  const full = steps ? { level: steps[steps.length - 1] } : {};

  const { ui, send } = useDeviceCommand(id, (why, message) => {
    if (message === "unknown device" && retries.current < RETRIES) {
      retries.current++;
      timer.current = setTimeout(() => send(1, full), RETRY_MS);
      return;
    }
    setError(why === "timeout" ? "The hub didn't answer. Check that it is running and online." : message ?? "The command could not be sent.");
    setPhase("failed");
  });

  function turnOn() {
    retries.current = 0;
    isOn.current = true;
    setPhase("sending");
    void send(1, full);
  }
  function turnOff() {
    if (isOn.current) void sendCommand(id, 0).catch(() => {});
    isOn.current = false;
  }

  useEffect(() => {
    if (!monitor) turnOn();
    // never leave a device running that nobody is looking at
    return () => {
      if (timer.current) clearTimeout(timer.current);
      turnOff();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (ui === "done") setPhase((p) => (p === "sending" ? "ask" : p));
  }, [ui]);

  const flipped = phase === "switch" && state?.src === "button" && state.at !== switchedAt.current;
  const works = () => {
    if (phase === "ask" && device.control.button) {
      switchedAt.current = state?.at;
      return setPhase("switch");
    }
    onWorks();
  };
  const again = () => (monitor ? setPhase("ask") : turnOn());

  if (phase === "check" || phase === "checkSwitch" || phase === "failed") {
    const list = phase === "failed" ? [] : phase === "check" ? checks : switchChecks;
    return (
      <div className="ad-mid" aria-live="polite">
        <h2>{phase === "failed" ? "It didn't answer" : "Let's find it"}</h2>
        <p className="muted">{phase === "failed" ? error : "Most of the time it is one of these:"}</p>
        {list.length > 0 && (
          <div style={{ width: "100%", textAlign: "left" }}>
            {list.map((c, i) => <div key={c} className="list-row"><span className="num muted">{i + 1}</span><span>{c}</span></div>)}
          </div>
        )}
        <div className="ad-row">
          <button type="button" className="btn btn-light" onClick={again}>Try again</button>
          <button type="button" className="btn" onClick={onWiring}>Show the wiring</button>
        </div>
        <button type="button" className="btn link-btn" onClick={onRemove}>Remove this device</button>
      </div>
    );
  }
  if (phase === "switch") {
    return (
      <div className="ad-mid" aria-live="polite">
        <div className="ad-big"><IGeneric size={32} /></div>
        <h2>{flipped ? "The switch works" : "Flip the wall switch once"}</h2>
        <p className="muted">{flipped ? "The home saw it." : `${device.name} should react, and this page notices it.`}</p>
        <div className="ad-row">
          <button type="button" className="btn btn-light" disabled={!flipped} onClick={onWorks}>Continue</button>
          {!flipped && <button type="button" className="btn" onClick={() => { turnOff(); setPhase("checkSwitch"); }}>Nothing happens</button>}
        </div>
      </div>
    );
  }
  if (phase === "sending") {
    return (
      <div className="ad-mid" aria-live="polite">
        <div className="ad-big"><span className="spin" style={{ width: 28, height: 28, margin: 0 }} /></div>
        <h2>Turning it on…</h2>
        <p className="muted">The hub is learning about the new device. This can take half a minute.</p>
      </div>
    );
  }
  const question = device.hw.out === "servo" || device.template === "fan" ? "Is it turning?" : "Is it on?";
  return (
    <div className="ad-mid" aria-live="polite">
      <div className={monitor && !state?.v ? "ad-big" : "ad-big live"}><DeviceIcon type={device.icon} size={34} /></div>
      <h2>{monitor ? `Now turn ${device.name} on by hand` : `${device.name} should be on now`}</h2>
      <p className="muted">
        {!monitor ? question : state?.watts === undefined
          ? "Waiting for the first reading. This can take up to a minute."
          : <>The home reads <b className="num" style={{ color: "#F2F3F5" }}>{wattsText(state.watts)}</b> ({state.v ? "on" : "off"}). Does it follow when you switch it?</>}
      </p>
      <div className="ad-row">
        <button type="button" className="btn btn-light" disabled={monitor && state?.watts === undefined} onClick={works}>Yes, it works</button>
        <button type="button" className="btn" onClick={() => { turnOff(); setPhase("check"); }}>No</button>
      </div>
    </div>
  );
}
