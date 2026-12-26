"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ProjectInventory, type Project } from "./ProjectInventory";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import {
  Activity,
  BookOpen,
  Boxes,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  CodeXml,
  FileChartColumn,
  Folder,
  GitPullRequest,
  LayoutDashboard,
  ListTree,
  LogOut,
  Menu,
  MessageSquare,
  Settings,
  X,
} from "lucide-react";
import {
  fetchProjects,
  getActiveProjectId,
  getCurrentUser,
  isAuthenticated,
  logout,
  setActiveProjectId,
} from "../lib/api";
import "./console.css";
import { FirstSteps } from "./Setup";


const sections = [
  [
    "Operations",
    [
      ["Overview", "dashboard", LayoutDashboard],
      ["Monitors", "monitoring", Activity],
      ["Incidents", "incidents", CircleAlert],
      ["Services", "services", Boxes],
      ["Reports", "reports", FileChartColumn],
      ["Code health", "code-health", CodeXml],
    ],
  ],
  [
    "Engineering",
    [
      ["Logs", "logs", ListTree],
      ["Changes", "changes", GitPullRequest],
      ["Feedback", "feedback", MessageSquare],
      ["Knowledge", "knowledge", BookOpen],
    ],
  ],
  [
    "Workspace",
    [
      ["Projects", "projects", Folder],
      ["Settings", "settings", Settings],
    ],
  ],
] as const;

type User = { full_name: string; organizations: { id: string; name: string }[] };

async function loadWorkspace() {
  if (!isAuthenticated()) {
    logout();
    throw new Error("Please sign in");
  }
  const user: User = await getCurrentUser();
  const org =
    user.organizations.find(
      (o) => o.id === localStorage.getItem("current_org_id"),
    ) ?? user.organizations[0];
  if (!org) throw new Error("No organization is available for this account.");
  localStorage.setItem("current_org_id", org.id);
  const projects: Project[] = await fetchProjects();
  const active =
    projects.find((p) => p.id === getActiveProjectId()) ??
    projects.find((p) => p.monitor_count > 0) ??
    projects.find((p) => p.service_count > 0) ?? projects[0];
  if (active) {
    localStorage.setItem("current_project_id", active.id);
    localStorage.setItem("current_project_name", active.name);
  } else {
    localStorage.removeItem("current_project_id");
    localStorage.removeItem("current_project_name");
  }
  return { user, org, projects, active };
}

function Workspace({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [menu, setMenu] = useState(false);
  const openMenu = useRef<HTMLButtonElement>(null);
  const closeMenu = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!menu) return;
    const trigger = openMenu.current;
    const desktop = window.matchMedia("(min-width: 901px)");
    const dismiss = () => setMenu(false);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeMenu.current?.focus();
    desktop.addEventListener("change", dismiss);
    return () => {
      desktop.removeEventListener("change", dismiss);
      document.body.style.overflow = previousOverflow;
      trigger?.focus({ preventScroll: true });
    };
  }, [menu]);
  const [revision, setRevision] = useState(0);
  const workspace = useQuery({
    queryKey: ["workspace", revision],
    queryFn: loadWorkspace,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  useEffect(() => {
    const change = () => setRevision((r) => r + 1);
    const storage = (e: StorageEvent) => {
      if (e.key === "access_token" || e.key === null) {
        window.location.reload();
        return;
      }
      if (["current_org_id", "current_project_id"].includes(e.key)) change();
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenu(false);
    };
    window.addEventListener("project-changed", change);
    window.addEventListener("storage", storage);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("project-changed", change);
      window.removeEventListener("storage", storage);
      window.removeEventListener("keydown", escape);
    };
  }, []);
  if (workspace.isError)
    return (
      <div className="iq-empty" role="alert">
        Workspace unavailable. {workspace.error.message}
        <button className="iq-button" onClick={() => workspace.refetch()}>
          Try again
        </button>
        <button onClick={logout}>Sign out</button>
      </div>
    );
  if (!workspace.data)
    return (
      <div role="status" className="iq-empty">
        Opening workspace…
      </div>
    );
  const { user, org, projects, active } = workspace.data;
  return (
    <div className="iq-shell">
      {menu && (
        <button
          aria-label="Close navigation"
          tabIndex={-1}
          className="iq-overlay"
          onClick={() => setMenu(false)}
        />
      )}
      <aside id="workspace-menu" aria-label="Workspace navigation"
        className={"iq-side" + (menu ? " shown" : "")}>
        <div className="iq-brand">
          <Activity size={27} strokeWidth={2.6} color="#42dfc1" />
          IncidentIQ
          <button
            ref={closeMenu}
            aria-label="Close"
            className="iq-mobile"
            onClick={() => setMenu(false)}
          >
            <X size={20} />
          </button>
        </div>
        <nav>
          {sections.map(([group, items]) => (
            <div key={group}>
              <h2>{group}</h2>
              {items.map(([title, href, Icon]) => (
                  <Link
                    key={href}
                    href={"/" + href}
                    onClick={() => setMenu(false)}
                    aria-current={
                      path.split("/")[1] === href ? "page" : undefined
                    }
                  >
                    <Icon size={17} />
                    {title}
                  </Link>
                ))}
            </div>
          ))}
        </nav>
        <div className="iq-user">
          <b>{user.full_name?.slice(0, 1)}</b>
          <span>
            {user.full_name}
            <small>{org.name}</small>
          </span>
          <button title="Sign out" aria-label="Sign out" onClick={logout}>
            <LogOut size={16} />
          </button>
        </div>
      </aside>
      <div className="iq-main" inert={menu}>
        <header className="iq-top">
          <button
            ref={openMenu}
            aria-controls="workspace-menu"
            aria-expanded={menu}
            aria-label="Open navigation"
            className="iq-mobile"
            onClick={() => setMenu(true)}
          >
            <Menu size={22} />
          </button>
          <span>{org.name}</span>
          <ChevronRight className="iq-divider" size={15} />
          {active ? (
            <label>
              <Folder size={16} />
              <select
                value={active.id}
                aria-label="Active project"
                onChange={(e) => {
                  const target = projects.find((p) => p.id === e.target.value);
                  if (target) {
                    if (path.startsWith("/incidents/"))
                      router.replace("/incidents");
                    if (["/monitoring", "/incidents", "/feedback", "/logs"].includes(path))
                      router.replace(path);
                    setActiveProjectId(target.id, target.name);
                  }
                }}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <ChevronDown size={15} />
            </label>
          ) : (
            <span>Getting started</span>
          )}
          <Link
            href="/settings"
            className="iq-top-settings"
            aria-label="Workspace settings"
          >
            <Settings size={18} />
          </Link>
        </header>
        <main className="iq-content" key={active?.id ?? "new"}>
          {!active && path !== "/projects" && path !== "/settings" ? (
            <FirstSteps />
          ) : (
            <ProjectInventory.Provider value={projects}>{children}</ProjectInventory.Provider>
          )}
        </main>
      </div>
    </div>
  );
}

export default function DashboardLayout({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { retry: 1, staleTime: 0, gcTime: 0 } },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <Workspace>{children}</Workspace>
    </QueryClientProvider>
  );
}
