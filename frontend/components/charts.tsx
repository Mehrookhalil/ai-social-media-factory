"use client";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const axis = { stroke: "rgb(var(--mute))", fontSize: 12, tickLine: false, axisLine: false } as const;
const tip = { contentStyle: { background: "rgb(var(--panel))", border: "1px solid rgb(var(--line))", borderRadius: 8, color: "rgb(var(--ink))" } };

export function AreaSeries({ data, x, y, height = 260 }: { data: any[]; x: string; y: string; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="rgb(var(--brand))" stopOpacity={0.35} /><stop offset="100%" stopColor="rgb(var(--brand))" stopOpacity={0} /></linearGradient></defs>
        <CartesianGrid stroke="rgb(var(--line))" vertical={false} />
        <XAxis dataKey={x} {...axis} />
        <YAxis {...axis} width={48} allowDecimals={false} />
        <Tooltip {...tip} />
        <Area type="monotone" dataKey={y} stroke="rgb(var(--brand))" strokeWidth={2} fill="url(#g)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function Bars({ data, x, y, height = 260 }: { data: any[]; x: string; y: string; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid stroke="rgb(var(--line))" vertical={false} />
        <XAxis dataKey={x} {...axis} interval={0} tickFormatter={(v: string) => (v?.length > 14 ? v.slice(0, 13) + "…" : v)} />
        <YAxis {...axis} width={48} allowDecimals={false} />
        <Tooltip {...tip} />
        <Bar dataKey={y} fill="rgb(var(--brand))" radius={[6, 6, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}
