import type { ReactNode } from "react";
import type { Role } from "../lib/types";
import "./dashboard.css";

export function DashboardHeader({ role, eyebrow, title, compact, children }: {
  role: Role;
  eyebrow?: string;
  title: string;
  compact?: boolean;
  children?: ReactNode;
}) {
  const imageName = role.toLowerCase().replace(/_/g, "-");
  return (
    <header className="dashboard-header" data-role={role} data-compact={compact || undefined}>
      <div className="dashboard-header__copy">
        {eyebrow && <p className="dashboard-header__context">{eyebrow}</p>}
        <h1 className="dashboard-header__title">{title}</h1>
        {children}
      </div>
      <div className="dashboard-header__art" aria-hidden="true">
        <img
          src={`/images/dashboards/${imageName}.webp`}
          alt=""
          width={1536}
          height={1024}
          fetchPriority="high"
        />
      </div>
    </header>
  );
}
