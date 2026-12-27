import { label, STATUS_LABELS, type Run, type Status } from "./api";

export function StatusBadge({ status }: Readonly<{ status: Status }>) {
  return (
    <span className={`badge badge-${status}`}>{STATUS_LABELS[status]}</span>
  );
}

export function RunBadge({ status }: Readonly<{ status: Run["status"] }>) {
  return <span className={`badge badge-${status}`}>{label(status)}</span>;
}
