"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { getApiToken, setApiToken } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/tasks/new", label: "Playground" },
  { href: "/tools", label: "Tools" },
  { href: "/data-sources", label: "Knowledge Base" },
  { href: "/retrieval", label: "Retrieval" },
  { href: "/memory", label: "Memory" },
  { href: "/benchmarks", label: "Benchmarks" },
  { href: "/models", label: "Models & Cost" },
];

export function Nav() {
  const pathname = usePathname();
  const [token, setToken] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setToken(getApiToken());
  }, []);

  function save() {
    setApiToken(token);
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  }

  return (
    <header className="card" style={{ borderRadius: 0, borderWidth: "0 0 1px 0" }}>
      <nav
        aria-label="Primary"
        style={{ maxWidth: 1100, margin: "0 auto", padding: "0.75rem 1.25rem" }}
      >
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div className="row" style={{ flexWrap: "wrap" }}>
            {LINKS.map((link) => (
              <Link
                key={link.href}
                href={link.href}
                aria-current={pathname === link.href ? "page" : undefined}
                style={{
                  padding: "0.3rem 0.6rem",
                  borderRadius: 6,
                  fontWeight: pathname === link.href ? 700 : 400,
                  background: pathname === link.href ? "var(--surface)" : "transparent",
                }}
              >
                {link.label}
              </Link>
            ))}
          </div>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              save();
            }}
            aria-label="API credentials"
          >
            <label htmlFor="api-token" style={{ margin: 0 }}>
              API token
            </label>
            <input
              id="api-token"
              type="password"
              placeholder="API token"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              style={{ width: 160 }}
              autoComplete="off"
            />
            <button type="submit">{saved ? "Saved" : "Save"}</button>
          </form>
        </div>
      </nav>
    </header>
  );
}
