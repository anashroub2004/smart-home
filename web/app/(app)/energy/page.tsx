"use client";

import { useMemo } from "react";
import { ICheck } from "@/components/Icons";
import { useConfig, useEnergyDaily, useEnergyWaste, useEvents, useHomeState, useHub } from "@/lib/home";
import { clock, dayKey } from "@/lib/format";
import { allDevices, C, hubDown, isToday, WASTE_CAUSE, wattsText, whText } from "@/lib/view";

const total = (d?: Record<string, number>) => Object.values(d ?? {}).reduce((a, b) => a + b, 0);

export default function EnergyPage() {
  const { data: config } = useConfig();
  const { data: state } = useHomeState();
  const down = hubDown(useHub());
  const { data: daily } = useEnergyDaily();
  const { list: events } = useEvents(400);
  const { data: wasteDay } = useEnergyWaste(dayKey());

  const today = daily?.[dayKey()];
  const todayWh = total(today);
  const yesterdayWh = total(daily?.[dayKey(new Date(Date.now() - 86_400_000))]);
  const now = new Date();
  const dayFrac = (now.getHours() * 60 + now.getMinutes()) / 1440;
  const yesterdaySoFar = yesterdayWh * dayFrac;
  const diffPct = yesterdaySoFar > 0 && today && !down ? Math.round(((todayWh - yesterdaySoFar) / yesterdaySoFar) * 100) : null;

  const waste = events.filter((e) => e.saved_wh && isToday(e.at));
  const wasteWh = waste.reduce((a, e) => a + (e.saved_wh ?? 0), 0);

  const week = useMemo(() => {
    const days = [];
    for (let i = 6; i >= 0; i--) {
      const d = new Date(Date.now() - i * 86_400_000);
      days.push({ label: i === 0 ? "Today" : d.toLocaleDateString("en-GB", { weekday: "short" }), wh: total(daily?.[dayKey(d)]), today: i === 0 });
    }
    const max = Math.max(1, ...days.map((d) => d.wh));
    return days.map((d) => ({ ...d, h: `${Math.max(4, (d.wh / max) * 100)}%` }));
  }, [daily]);

  const wasted = useMemo(() => {
    const labels = Object.fromEntries(allDevices(config).map((d) => [d.id, d.label]));
    const byCause: Record<string, number> = {};
    const byDev: { name: string; wh: number; cause: string }[] = [];
    for (const [dev, causes] of Object.entries(wasteDay ?? {})) {
      let top = "", topWh = 0, sum = 0;
      for (const [cause, v] of Object.entries(causes ?? {})) {
        byCause[cause] = (byCause[cause] ?? 0) + (v ?? 0);
        sum += v ?? 0;
        if ((v ?? 0) > topWh) [top, topWh] = [cause, v ?? 0];
      }
      if (sum > 0.005) byDev.push({ name: labels[dev] ?? dev, wh: sum, cause: top });
    }
    const total = Object.values(byCause).reduce((a, b) => a + b, 0);
    const causes = Object.keys(WASTE_CAUSE).filter((c) => (byCause[c] ?? 0) > 0.005)
      .map((c) => ({ id: c, wh: byCause[c], pct: total ? `${(byCause[c] / total) * 100}%` : "0%" }));
    return { total, causes, devices: byDev.sort((a, b) => b.wh - a.wh).slice(0, 4) };
  }, [config, wasteDay]);

  const byDevice = useMemo(() => {
    const rows = [{ name: "Hub, nodes & sensors", wh: today?._base ?? 0 }];
    for (const d of allDevices(config)) if (d.cfg.caps?.energy !== "none") rows.push({ name: d.label, wh: today?.[d.id] ?? 0 });
    const max = Math.max(0.001, ...rows.map((r) => r.wh));
    return rows.sort((a, b) => b.wh - a.wh).map((r) => ({ ...r, pct: `${(r.wh / max) * 100}%` }));
  }, [config, today]);

  const withEnergy = (kind: string) => allDevices(config).filter((d) => d.cfg.caps?.energy === kind).map((d) => d.label.toLowerCase());
  const measured = withEnergy("ina");
  const estimated = withEnergy("estimate");

  return (
    <>
      <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700 }}>Energy</h1>
      <section>
        <div className="num" style={{ fontSize: 52, fontWeight: 700, letterSpacing: "-0.03em", lineHeight: 1 }}>
          {Math.round(todayWh)}
          <span style={{ fontSize: 20, color: "#9BA1AA", fontWeight: 600 }}> Wh today</span>
        </div>
        <div style={{ marginTop: 8, fontSize: 14, color: "#9BA1AA" }}>
          {diffPct !== null && (
            <>
              <span style={{ color: diffPct <= 0 ? C.good : C.warn, fontWeight: 700 }}>
                {Math.abs(diffPct)}% {diffPct <= 0 ? "less" : "more"}
              </span>{" "}
              than yesterday's average pace ·{" "}
            </>
          )}
          {down ? "power now is unknown, the hub is silent" : <>using <span className="num" style={{ color: "#F2F3F5", fontWeight: 700 }}>{wattsText(state?.power_w)}</span> now</>}
        </div>
      </section>

      <section className="card" style={{ display: "flex", gap: 14, alignItems: "flex-start" }}>
        <div style={{ width: 40, height: 40, borderRadius: "50%", background: "#13261B", color: "#34C759", display: "flex", alignItems: "center", justifyContent: "center", flex: "none" }}>
          <ICheck size={20} />
        </div>
        <div style={{ flex: 1 }}>
          <div style={{ fontWeight: 700, fontSize: 15 }}>
            Waste stopped today · <span className="num">{whText(wasteWh)}</span>
          </div>
          {waste.slice(0, 5).map((e, i) => (
            <div key={e.id} className="list-row" style={i === 0 ? { paddingTop: 10 } : undefined}>
              <span style={{ flex: 1 }}>{e.title.replace(" turned off", " auto-off")} · {e.short?.split(" · ")[0].toLowerCase()}</span>
              <span className="muted num">{clock(e.at)}</span>
            </div>
          ))}
          {!waste.length && <div className="muted" style={{ fontSize: 13, marginTop: 6 }}>{today ? "Nothing left running in an empty room so far today." : "No data from today yet."}</div>}
        </div>
      </section>

      <section className="card">
        <h2 className="h-label">Wasted today · <span className="num">{whText(wasted.total)}</span></h2>
        {wasted.causes.map((c) => (
          <div key={c.id} className="list-row" style={{ alignItems: "flex-start" }}>
            <span className="dot" style={{ background: WASTE_CAUSE[c.id].color, marginTop: 6 }} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div>{WASTE_CAUSE[c.id].label}</div>
              <div className="muted" style={{ fontSize: 12.5, marginTop: 2 }}>{WASTE_CAUSE[c.id].hint}</div>
            </div>
            <div className="conf" style={{ maxWidth: 90, marginTop: 7 }}><span style={{ width: c.pct, background: WASTE_CAUSE[c.id].color }} /></div>
            <span className="num" style={{ width: 64, textAlign: "right" }}>{whText(c.wh)}</span>
          </div>
        ))}
        {wasted.devices.length > 0 && (
          <div className="muted" style={{ fontSize: 12.5, marginTop: 8 }}>
            Most: {wasted.devices.map((d) => `${d.name} ${whText(d.wh)}`).join(" · ")}
          </div>
        )}
        {!wasted.causes.length && <div className="empty">{today ? "No energy used in empty rooms today." : "No data from today yet."}</div>}
        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
          Counted only while the sensors confirm that the room is empty.
        </div>
      </section>

      <section className="card">
        <h2 className="h-label">This week</h2>
        <div className="wbars" role="img" aria-label="Daily energy for the last 7 days">
          {week.map((w) => (
            <div key={w.label} className="wbar">
              <span className="num muted" style={{ fontSize: 11 }}>{Math.round(w.wh)}</span>
              <span className={w.today ? "bar today" : "bar"} style={{ height: w.h }} />
              <span className="muted" style={{ fontSize: 12 }}>{w.label}</span>
            </div>
          ))}
        </div>
        <div className="muted" style={{ fontSize: 12, marginTop: 10 }}>Wh per day · today is still counting</div>
      </section>

      <section className="card">
        <h2 className="h-label">Where it went today</h2>
        {byDevice.map((b) => (
          <div key={b.name} className="list-row">
            <span style={{ flex: 1 }}>{b.name}</span>
            <div className="conf" style={{ maxWidth: 120 }}><span style={{ width: b.pct, background: "#ECEEF1" }} /></div>
            <span className="num" style={{ width: 64, textAlign: "right" }}>{whText(b.wh)}</span>
          </div>
        ))}
        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
          {measured.length > 0 && <>Measured by INA226 sensors: {measured.join(", ")}. </>}
          {estimated.length > 0 && <>Estimated from the rated power: {estimated.join(", ")}. </>}
          The hub, nodes and sensors are the whole home minus these devices, or an estimate while the main meter is silent.
        </div>
      </section>
    </>
  );
}
