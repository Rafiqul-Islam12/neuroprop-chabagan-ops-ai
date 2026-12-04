import React from "react";
import { AlertTriangle, Bot, CheckCircle2, Cpu, Leaf, Loader2, User } from "lucide-react";
import type { ApiErr } from "../api";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

export function Card({ title, subtitle, right, children, className = "" }: any) {
  return (
    <section className={cx("rounded-2xl border border-line bg-surface p-5 card-shadow rise", className)}>
      {(title || right) && (
        <header className="mb-3 flex items-start justify-between gap-3">
          <div>
            {title && <h3 className="text-[15px] font-medium text-ink">{title}</h3>}
            {subtitle && <p className="mt-0.5 text-xs text-faint">{subtitle}</p>}
          </div>
          {right}
        </header>
      )}
      {children}
    </section>
  );
}

const tones: Record<string, string> = {
  green: "bg-tea/15 text-bud border-tea/40",
  leaf: "bg-leaf/15 text-leaf border-leaf/40",
  amber: "bg-amber/15 text-amber border-amber/40",
  coral: "bg-coral/15 text-coral border-coral/40",
  violet: "bg-violet/15 text-violet border-violet/40",
  sky: "bg-sky/15 text-sky border-sky/40",
  gray: "bg-surface2 text-muted border-line",
};

export function Badge({ tone = "gray", children, className = "" }: any) {
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium", tones[tone], className)}>
      {children}
    </span>
  );
}

export function SeverityBadge({ sev }: { sev: string }) {
  const tone = sev === "SEV-1" ? "coral" : sev === "SEV-2" ? "amber" : sev === "SEV-3" ? "sky" : "violet";
  return <Badge tone={tone}>{sev}</Badge>;
}

export function StatusBadge({ status }: { status: string }) {
  const tone = status === "RESOLVED" ? "green" : status === "ESCALATED" ? "coral" : status === "NEEDS_REVIEW" ? "amber"
    : status === "AWAITING_APPROVAL" ? "amber" : "sky";
  return <Badge tone={tone}>{status.replace("_", " ").toLowerCase()}</Badge>;
}

/** Who made a record: the machine pipeline, the AI (S6) or a human. */
export function ActorBadge({ actor, role }: { actor: string; role: string }) {
  if (role === "pipeline" || actor === "platform") return <Badge tone="green"><Cpu size={12} /> platform</Badge>;
  if (role === "agent" || actor.startsWith("ai")) return <Badge tone="violet"><Bot size={12} /> AI suggested</Badge>;
  return <Badge tone="amber"><User size={12} /> {actor} · {role}</Badge>;
}

export function Stat({ label, value, sub, tone = "ink" }: any) {
  const color: Record<string, string> = { ink: "text-ink", leaf: "text-leaf", bud: "text-bud", coral: "text-coral", amber: "text-amber", tea: "text-tea" };
  return (
    <div className="rounded-lg border border-line bg-surface2/60 px-3 py-2.5">
      <div className="text-xs text-muted">{label}</div>
      <div className={cx("mt-0.5 text-2xl font-semibold tracking-tight", color[tone])}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-faint">{sub}</div>}
    </div>
  );
}

export function Button({ variant = "secondary", className = "", children, ...rest }: any) {
  const v: Record<string, string> = {
    primary: "bg-tea text-onTea hover:bg-tea/90 border-tea",
    secondary: "bg-surface2 text-ink hover:bg-line/60 border-line",
    ghost: "bg-transparent text-muted hover:bg-surface2 border-transparent",
    danger: "bg-coral/15 text-coral hover:bg-coral/25 border-coral/50",
  };
  return (
    <button
      className={cx("inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm font-medium transition disabled:opacity-50", v[variant], className)}
      {...rest}
    >
      {children}
    </button>
  );
}

export function Segmented({ value, options, onChange }: { value: string; options: { value: string; label: string }[]; onChange: (v: string) => void }) {
  return (
    <div className="inline-flex rounded-md border border-line bg-surface2 p-0.5">
      {options.map((o) => (
        <button key={o.value} onClick={() => onChange(o.value)}
          className={cx("rounded px-2.5 py-1 text-xs font-medium transition",
            value === o.value ? "bg-tea text-onTea" : "text-muted hover:text-ink")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Loading({ label = "Steeping the numbers" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-8 text-sm text-muted">
      <Leaf size={16} className="leaf-pulse text-leaf" /> {label}…
    </div>
  );
}

export function Spinner() {
  return <Loader2 size={14} className="animate-spin" />;
}

export function ErrorBox({ err }: { err: ApiErr | null }) {
  if (!err) return null;
  return (
    <div className="rounded-lg border border-coral/50 bg-coral/10 p-3 text-sm rise">
      <div className="flex items-center gap-2 font-medium text-coral">
        <AlertTriangle size={16} /> {err.status ? `${err.status} · ` : ""}{err.error}
      </div>
      <div className="mt-1 text-ink">{err.message}</div>
      {err.detail && <div className="mt-0.5 text-muted">{err.detail}</div>}
    </div>
  );
}

export function OkBox({ children }: any) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-tea/50 bg-tea/10 p-3 text-sm text-ink rise">
      <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-leaf" /> <div>{children}</div>
    </div>
  );
}

export function Empty({ title, body, action }: any) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-line py-10 text-center">
      <Leaf className="text-leaf" />
      <div className="font-medium">{title}</div>
      <div className="max-w-md text-sm text-muted">{body}</div>
      {action}
    </div>
  );
}

/** A thin horizontal bar, value in [0, 1]. */
export function Bar({ value, tone = "leaf" }: { value: number; tone?: string }) {
  const bg: Record<string, string> = { leaf: "bg-leaf", coral: "bg-coral", amber: "bg-amber", tea: "bg-tea", sky: "bg-sky" };
  return (
    <div className="h-2 w-full overflow-hidden rounded bg-line/70">
      <div className={cx("h-2 rounded", bg[tone])} style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
    </div>
  );
}
