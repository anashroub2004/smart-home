"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Clock } from "@/components/Clock";
import { RoomBlock } from "@/components/RoomBlock";
import { IBell, IGear, IHistory, IHouse, ILeave, IMoon, ISparkle } from "@/components/Icons";
import { useToast } from "@/components/Toast";
import { answerSuggestion, useAiSchedule, useAlerts, useConfig, useHomeState, useHub, useNodes, useScene, useSuggestions } from "@/lib/home";
import { useActivitySeen } from "@/lib/seen";
import { roomStatus } from "@/lib/sensors";
import { C, dateLine, greeting, hubDown, hubText, nodeUi, sortedRooms } from "@/lib/view";

const SCENE_ICON: Record<string, typeof IHouse> = { home: IHouse, away: ILeave, sleep: IMoon };

export default function HomePage() {
  const { data: config, loading } = useConfig();
  const { data: state } = useHomeState();
  const { data: nodes } = useNodes();
  const { data: schedule } = useAiSchedule();
  const { list: suggestions } = useSuggestions();
  const { list: alerts } = useAlerts(30);
  const hub = useHub();
  const toast = useToast();
  const scene = useScene(state?.scene, () => toast("The scene was not confirmed. Check your home."));
  const seen = useActivitySeen();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(t);
  }, []);

  if (loading)
    return hub.link !== "offline" ? <div className="skeleton" /> : (
      <div className="card">
        <div style={{ fontWeight: 700 }}>No connection</div>
        <div className="muted" style={{ fontSize: 13.5, marginTop: 4 }}>Check this phone&apos;s internet. Your home appears here as soon as it is back.</div>
      </div>
    );
  if (!config)
    return (
      <div className="card">
        <div style={{ fontWeight: 700 }}>No configuration yet</div>
        <div className="muted" style={{ fontSize: 13.5, marginTop: 4 }}>Start the hub (or, on a computer, the simulator: python pi/sim_house.py --fast)</div>
      </div>
    );

  const rooms = sortedRooms(config).filter(([id, r]) => roomStatus(id, r, state, nodes) === "ready"); // the rest waits in Settings
  const offlineNodes = Object.entries(nodes ?? {}).filter(([id, n]) => !n.online && config.nodes[id]).map(([id]) => id);
  const down = hubDown(hub);
  const live = !down && hub.link !== "offline";
  const noBoards = rooms.length > 0 && rooms.every(([, r]) => nodeUi(nodes, r.node) === "never");
  const failed = () => toast("Could not send it. Check your connection.");
  const lockout = (state?.door?.lockout_until ?? 0) > Date.now();
  const occCount = rooms.filter(([id, r]) => state?.rooms?.[id]?.occ && nodeUi(nodes, r.node) === "online").length;
  const power = state?.power_w ?? 0;

  let statusText = `All quiet · ${occCount} ${occCount === 1 ? "room" : "rooms"} occupied · ${power.toFixed(1)} W`;
  let statusDot = C.good;
  const problem = hubText(hub);
  if (problem) [statusText, statusDot] = [problem, C.warn];
  else if (hub.link === "loading") [statusText, statusDot] = ["Connecting to your home…", C.dim];
  else if (noBoards) [statusText, statusDot] = ["The hub is on. Waiting for the first board to connect.", C.warn];
  else if (offlineNodes.length > 1) [statusText, statusDot] = [`${offlineNodes.length} boards are offline`, C.warn];
  else if (offlineNodes.length) [statusText, statusDot] = [`${config.nodes[offlineNodes[0]]?.name ?? offlineNodes[0]} is offline`, C.warn];
  else if (lockout) [statusText, statusDot] = ["Front door keypad is locked", C.warn];

  const unread = alerts.filter((a) => a.at > seen).length;
  const topSug = live ? suggestions.find((s) => !s.response) : undefined;
  const plan = Object.values((!down && schedule) || {})
    .filter((d) => (d.action === "schedule_on" || d.action === "keep_on") && d.title)
    .sort((a, b) => (a.time ?? "").localeCompare(b.time ?? ""));
  const scenes = Object.entries(config.scenes ?? {}).sort(([, a], [, b]) => (a.order ?? 0) - (b.order ?? 0));

  return (
    <>
      <header style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12 }}>
        <div>
          <Clock />
          <div style={{ fontSize: 13, color: "#9BA1AA" }}>{dateLine(now)}</div>
          <h1 style={{ margin: "2px 0 0", fontSize: 30, fontWeight: 700, letterSpacing: "-0.02em" }}>{greeting(now)}</h1>
          <div className="status">
            <span className="dot" style={{ background: statusDot }} />
            <span>{statusText}</span>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <Link href="/history" className="icon-btn" aria-label="History"><IHistory size={20} /></Link>
          <Link href="/activity" className="icon-btn" aria-label="Activity">
            <IBell size={20} />
            {unread > 0 && <span className="badge">{unread > 9 ? "9+" : unread}</span>}
          </Link>
          <Link href="/settings" className="icon-btn" aria-label="Settings"><IGear size={20} /></Link>
        </div>
      </header>

      {scenes.length > 0 && (
        <div className="scenes" role="group" aria-label="Scenes">
          {scenes.map(([id, s]) => {
            const Icon = SCENE_ICON[id] ?? IHouse;
            const waiting = scene.waiting === id;
            const on = !down && (scene.waiting ? waiting : state?.scene === id);
            return (
              <button key={id} type="button" className={on ? "scene on" : "scene"} aria-pressed={on} aria-busy={waiting} disabled={!live || noBoards} onClick={() => scene.apply(id, s.set)}>
                {waiting ? <span className="spin" style={{ width: 18, height: 18, margin: 0 }} /> : <Icon size={18} sw={1.9} />}
                {s.name}
              </button>
            );
          })}
        </div>
      )}

      {topSug && (
        <div className="card suggest">
          <div style={{ width: 36, height: 36, borderRadius: "50%", background: "#1E2A3F", color: "#8FB8FF", display: "flex", alignItems: "center", justifyContent: "center", flex: "none" }}>
            <ISparkle size={18} sw={1.9} />
          </div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: 15 }}>{topSug.title}</div>
            <div className="muted" style={{ fontSize: 13.5, marginTop: 3 }}>{topSug.why}</div>
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              <button type="button" className="btn btn-light" onClick={() => answerSuggestion(topSug.id, topSug, true).catch(failed)}>Yes</button>
              <button type="button" className="btn" onClick={() => answerSuggestion(topSug.id, topSug, false).catch(failed)}>Not now</button>
            </div>
          </div>
        </div>
      )}

      <section>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <h2 className="h-label">Next hour</h2>
          <Link href="/insights" className="btn link-btn">All insights</Link>
        </div>
        <div className="timeline">
          {plan.map((p) => (
            <div key={p.device} className="tl-item">
              <div className="num" style={{ fontSize: 13, fontWeight: 700, color: "#8FB8FF" }}>{p.time}</div>
              <div style={{ fontSize: 14, fontWeight: 600, marginTop: 4 }}>{p.title}</div>
              <div className="muted num" style={{ fontSize: 12.5, marginTop: 2 }}>{Math.round(p.p_on * 100)}% sure</div>
            </div>
          ))}
          {!plan.length && (
            <div className="tl-item">
              <div style={{ fontSize: 14, fontWeight: 600 }}>{down ? "No plan while the hub is silent" : "Nothing planned"}</div>
              <div className="muted" style={{ fontSize: 12.5, marginTop: 2 }}>{down ? "The AI runs on the hub." : "The AI acts when it is sure enough. Otherwise it asks you."}</div>
            </div>
          )}
        </div>
      </section>

      <div className="rooms-grid">
        {rooms.map(([id, room]) => (
          <RoomBlock key={id} id={id} room={room} state={state?.rooms?.[id]} devices={state?.devices} conn={nodeUi(nodes, room.node)} />
        ))}
      </div>
    </>
  );
}
