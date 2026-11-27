// Small shared UI bits.
export function Pill({ kind, children }: { kind: string; children: React.ReactNode }) {
  return <span className={`pill ${kind}`}>{children}</span>;
}

const STATUS_KIND: Record<string, string> = {
  approved: "ok", drafted: "info", pending: "gray", unanswered: "warn",
  rejected: "bad", proposed: "info", submitted: "ok", open: "gray",
  in_progress: "info", closed: "gray", retired: "gray", draft: "warn",
  library: "ok", generated: "info", manual: "warn",
};

export function StatusPill({ status }: { status: string | null | undefined }) {
  if (!status) return <span className="muted">—</span>;
  return <Pill kind={STATUS_KIND[status] ?? "gray"}>{status.replace(/_/g, " ")}</Pill>;
}

export function Conf({ value }: { value: number | null | undefined }) {
  if (value == null) return <span className="muted">—</span>;
  return <span className="mono">{(value * 100).toFixed(0)}%</span>;
}
