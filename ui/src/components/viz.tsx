import React from "react";
import { cx } from "./ui";

export const STAGES = ["Collect", "Observe", "Correlate", "Attribute", "Decide", "Remediate", "Verify", "Learn"];
const STAGE_TONE = ["#1E7CBA", "#167A46", "#5C961C", "#704CDC", "#C47C10", "#D6483A", "#167A46", "#1E7CBA"];

/** The eight-stage chain as an animated flow. `stages` comes from a Part II report (optional). */
export function StageFlow({ stages, active, compact = false }: { stages?: any[]; active?: string; compact?: boolean }) {
  const byName: Record<string, any> = {};
  (stages || []).forEach((s) => (byName[s.stage] = s));
  return (
    <div className="overflow-x-auto">
      <div className="flex min-w-[760px] items-stretch gap-1.5">
        {STAGES.map((name, i) => {
          const s = byName[name];
          const ran = !!s;
          const stopped = s?.stopped;
          const skipped = stages && !ran;
          return (
            <React.Fragment key={name}>
              <div className={cx("relative flex-1 rounded-xl border p-2.5 transition", ran ? "bg-surface" : "bg-surface2/60",
                stopped ? "border-amber" : active === name ? "border-violet ai-glow" : "border-line", skipped && "opacity-45")}>
                <div className="flex items-center gap-1.5">
                  <span className="grid h-5 w-5 place-items-center rounded-full text-[10px] font-bold text-white" style={{ background: STAGE_TONE[i] }}>{i + 1}</span>
                  <span className="text-[13px] font-semibold">{name}</span>
                </div>
                {!compact && (
                  <div className="mt-1 line-clamp-3 text-[11px] leading-snug text-muted">
                    {s ? (stopped ? <span className="text-amber">stopped: {stopped}</span> : s.summary) : skipped ? "not reached" : ""}
                  </div>
                )}
                {s?.ms !== undefined && !compact && <div className="mt-1 text-[10px] text-faint">{s.ms} ms</div>}
              </div>
              {i < STAGES.length - 1 && (
                <svg width="16" className="shrink-0 self-center" height="10"><line x1="0" y1="5" x2="16" y2="5" stroke="rgb(var(--tea))" strokeWidth="2" className="flow-line" /></svg>
              )}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}

/** Small responsive line/area chart in SVG (no chart library needed). */
export function LineChart({ data, height = 120, color = "rgb(var(--tea))", threshold, labels, fmt = (v: number) => v.toFixed(3) }:
  { data: number[]; height?: number; color?: string; threshold?: number; labels?: string[]; fmt?: (v: number) => string }) {
  if (!data?.length) return <div className="text-sm text-faint">no data</div>;
  const w = 600, h = height, pad = 4;
  const max = Math.max(...data, threshold || 0) * 1.1 || 1;
  const x = (i: number) => pad + (i / Math.max(1, data.length - 1)) * (w - 2 * pad);
  const y = (v: number) => h - pad - (v / max) * (h - 2 * pad);
  const d = data.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  return (
    <div>
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full" preserveAspectRatio="none" style={{ height }}>
        <defs><linearGradient id="lg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={color} stopOpacity=".28" /><stop offset="1" stopColor={color} stopOpacity="0" /></linearGradient></defs>
        <path d={`${d} L${x(data.length - 1)},${h - pad} L${x(0)},${h - pad} Z`} fill="url(#lg)" />
        <path d={d} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
        {threshold !== undefined && <line x1="0" x2={w} y1={y(threshold)} y2={y(threshold)} stroke="rgb(var(--coral))" strokeDasharray="5 5" vectorEffect="non-scaling-stroke" />}
      </svg>
      <div className="mt-1 flex justify-between text-[10px] text-faint">
        <span>{labels?.[0] || ""}</span><span>max {fmt(Math.max(...data))}</span><span>{labels?.[1] || ""}</span>
      </div>
    </div>
  );
}

export function Ring({ value, label, color = "rgb(var(--tea))", size = 84 }: { value: number; label: string; color?: string; size?: number }) {
  const r = 34, c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className="flex flex-col items-center">
      <svg width={size} height={size} viewBox="0 0 84 84">
        <circle cx="42" cy="42" r={r} fill="none" stroke="rgb(var(--surface2))" strokeWidth="8" />
        <circle cx="42" cy="42" r={r} fill="none" stroke={color} strokeWidth="8" strokeLinecap="round"
          strokeDasharray={`${c * v} ${c}`} transform="rotate(-90 42 42)" style={{ transition: "stroke-dasharray .8s" }} />
        <text x="42" y="47" textAnchor="middle" fontSize="16" fontWeight="700" fill="rgb(var(--ink))">{Math.round(v * 100)}%</text>
      </svg>
      <div className="mt-1 text-xs text-muted">{label}</div>
    </div>
  );
}

export function HBars({ rows }: { rows: { label: string; value: number; tone?: string; note?: string }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div className="space-y-1.5">
      {rows.map((r) => (
        <div key={r.label} className="grid grid-cols-[minmax(0,180px)_1fr_70px] items-center gap-2 text-xs">
          <span className="truncate text-muted" title={r.label}>{r.label}</span>
          <div className="h-2.5 overflow-hidden rounded-full bg-surface2">
            <div className="h-full rounded-full" style={{ width: `${(r.value / max) * 100}%`, background: r.tone || "rgb(var(--tea))", transition: "width .7s" }} />
          </div>
          <span className="text-right font-mono">{r.value.toLocaleString()}</span>
        </div>
      ))}
    </div>
  );
}

/** A big friendly tea leaf (original illustration). */
export function TeaLeaf({ size = 220 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 220 220" className="sway drop-shadow-xl">
      <defs>
        <linearGradient id="leafG" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#9BD35A" /><stop offset=".55" stopColor="#3E9A3C" /><stop offset="1" stopColor="#14663A" /></linearGradient>
        <linearGradient id="leafG2" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#CFEA9B" /><stop offset="1" stopColor="#5DAA3F" /></linearGradient>
      </defs>
      <path d="M110 205 C 60 170, 30 120, 48 62 C 62 22, 110 10, 150 18 C 190 30, 200 80, 184 120 C 168 165, 140 190, 110 205 Z" fill="url(#leafG)" />
      <path d="M110 200 C 118 150, 132 100, 162 34" stroke="#E8F6D2" strokeWidth="4" fill="none" strokeLinecap="round" opacity=".9" />
      {[[120, 160, 70, 140], [126, 130, 74, 102], [134, 102, 84, 70], [146, 72, 104, 44], [122, 156, 170, 128], [130, 124, 178, 96], [140, 94, 182, 66]].map(([x1, y1, x2, y2], i) => (
        <path key={i} d={`M${x1} ${y1} Q ${(x1 + x2) / 2} ${(y1 + y2) / 2 - 8} ${x2} ${y2}`} stroke="#E8F6D2" strokeWidth="2" fill="none" opacity=".55" />
      ))}
      <path d="M62 196 C 40 182, 30 160, 40 140 C 58 150, 70 170, 62 196 Z" fill="url(#leafG2)" opacity=".95" />
      <circle cx="176" cy="44" r="7" fill="#B6E07A" opacity=".8" /><circle cx="190" cy="66" r="4" fill="#B6E07A" opacity=".6" />
    </svg>
  );
}

export function Verdict({ v }: { v: string }) {
  const map: Record<string, string> = {
    cause: "bg-coral/15 text-coral border-coral/40", contributing: "bg-amber/15 text-amber border-amber/40",
    ruled_out: "bg-surface2 text-muted border-line", latent_risk: "bg-amber/15 text-amber border-amber/40",
    emergency: "bg-sky/15 text-sky border-sky/40", fix_attempt: "bg-tea/15 text-bud border-tea/40",
    ignored: "bg-surface2 text-faint border-line", unknown: "bg-violet/15 text-violet border-violet/40",
  };
  return <span className={cx("inline-flex rounded-md border px-1.5 py-0.5 text-[11px] font-medium", map[v] || map.ruled_out)}>{v.replace("_", " ")}</span>;
}
