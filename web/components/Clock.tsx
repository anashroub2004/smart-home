"use client";

import { useEffect, useState } from "react";
import { clock } from "@/lib/format";

/** The time now. It changes together with the phone's own clock, not up to a minute later. */
export function Clock() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const text = clock(now);
  return <time className="num home-clock" dateTime={text}>{text}</time>;
}
