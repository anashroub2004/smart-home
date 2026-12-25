"use client";

import { usePathname } from "next/navigation";
import { useHub } from "@/lib/home";
import { hubText } from "@/lib/view";

/** Says why the values on the screen are not live. Home says it under the greeting. */
export function LinkBanner() {
  const hub = useHub();
  const path = usePathname();
  const text = hubText(hub);
  if (!text || path === "/") return null;
  return <div className="ad-note warn" role="status">{text}</div>;
}
