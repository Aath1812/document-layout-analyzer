import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../features/auth/AuthContext";
import { Logo } from "../features/auth/LoginPage";
import { IconChart, IconCpu, IconDashboard, IconFile, IconLogout } from "./icons";

const NAV = [
  { to: "/", label: "Dashboard", end: true, Icon: IconDashboard },
  { to: "/documents", label: "Documents", Icon: IconFile },
  { to: "/jobs", label: "Inference jobs", Icon: IconCpu },
  { to: "/models", label: "Model evaluation", Icon: IconChart },
];

export default function AppShell() {
  const { user, logout } = useAuth();
  const initial = (user?.email ?? "?").charAt(0).toUpperCase();
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-white/5 bg-slate-950/95 shadow-lg shadow-slate-950/10 backdrop-blur">
        {/* Phones/tablets: two rows (logo + account, then a swipeable nav row) so Sign out is never off-screen. */}
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-6 gap-y-1 px-4 py-2 lg:h-16 lg:flex-nowrap lg:py-0">
          <div className="shrink-0 whitespace-nowrap">
            <Logo dark />
          </div>
          <nav className="order-last -mx-1 flex w-full gap-1 overflow-x-auto pb-1 lg:order-none lg:mx-0 lg:w-auto lg:overflow-visible lg:pb-0">
            {NAV.map(({ to, label, end, Icon }) => (
              <NavLink key={to} to={to} end={end}
                className={({ isActive }) =>
                  `inline-flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                    isActive
                      ? "bg-white/10 text-white shadow-inner ring-1 ring-white/10"
                      : "text-slate-400 hover:bg-white/5 hover:text-white"}`}>
                <Icon className="h-4 w-4 opacity-80" />
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex shrink-0 items-center gap-3 text-sm text-slate-300">
            {user && (
              <>
                <div className="flex items-center gap-2" title={user.email}>
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-brand-400 to-violet-500 text-sm font-semibold text-white shadow-md shadow-brand-900/40">
                    {initial}
                  </span>
                  <span className="hidden max-w-[220px] truncate text-slate-300 xl:inline">{user.email}</span>
                </div>
                <span className="chip bg-white/10 text-[11px] tracking-wide text-slate-200 ring-1 ring-white/10">{user.role}</span>
                {user.id && (
                  <button className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-slate-300 transition hover:bg-white/10 hover:text-white"
                          onClick={logout}>
                    <IconLogout className="h-4 w-4" />
                    Sign out
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-[1600px] animate-fade-up px-4 py-6 lg:px-6">
        <Outlet />
      </main>
    </div>
  );
}
