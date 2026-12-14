import * as Menu from "@radix-ui/react-dropdown-menu";
import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { Navigate, NavLink, Outlet, useLocation } from "react-router-dom";
import { toast } from "sonner";
import { type Role, signInPath } from "../api/client";
import { useAuth } from "../lib/auth";

const NAV: Record<Role, { to: string; label: string }[]> = {
  evaluator: [
    { to: "/dashboard", label: "Dashboard" },
    { to: "/repositories", label: "Repositories" },
    { to: "/resumes", label: "Resumes" },
    { to: "/assessments", label: "Assessments" },
    { to: "/assignments", label: "Invitations" },
    { to: "/evaluations", label: "Results" },
  ],
  candidate: [
    { to: "/dashboard", label: "Dashboard" },
    { to: "/my-resume", label: "My resume" },
    { to: "/interviews", label: "Assigned" },
    { to: "/completed", label: "Completed" },
  ],
  admin: [{ to: "/health", label: "System health" }],
};

const THEME_KEY = "skilltrace.theme";
const item =
  "cursor-pointer rounded-full px-3 py-1.5 outline-none data-[highlighted]:bg-paper";

export function AppShell() {
  const { user, signOut } = useAuth();
  const { pathname } = useLocation();
  const [dark, setDark] = useState(() => localStorage.getItem(THEME_KEY) === "dark");

  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
  }, [dark]);

  if (!user) return <Navigate to={signInPath(pathname)} replace />;
  return (
    <div className="mx-auto max-w-[1200px] px-4 pb-12 sm:px-6">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 py-4">
        <span className="text-lg font-bold">SkillTrace AI</span>
        <nav aria-label="Main" className="order-last flex w-full gap-1 overflow-x-auto md:order-none md:w-auto">
          {NAV[user.role].map(({ to, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `whitespace-nowrap rounded-full px-3 py-1.5 ${isActive ? "bg-graphite text-sheet" : "hover:bg-rule"}`
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <Menu.Root>
          <Menu.Trigger className="ml-auto flex items-center gap-1 rounded-full px-3 py-1.5 hover:bg-rule">
            {user.name} <ChevronDown aria-hidden size={16} />
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content
              align="end"
              sideOffset={6}
              className="min-w-48 rounded-xl border border-rule bg-sheet p-1.5 text-graphite shadow-float"
            >
              <Menu.Label className="px-3 py-1.5 text-sm text-pencil">{user.email}</Menu.Label>
              <Menu.Item className={item} onSelect={() => setDark((d) => !d)}>
                {dark ? "Use light theme" : "Use dark theme"}
              </Menu.Item>
              <Menu.Item
                className={item}
                onSelect={() => {
                  signOut();
                  toast.success("Signed out");
                }}
              >
                Sign out
              </Menu.Item>
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
      </header>
      <main className="rounded-xl border border-rule bg-sheet p-6 sm:p-8">
        <Outlet />
      </main>
    </div>
  );
}
