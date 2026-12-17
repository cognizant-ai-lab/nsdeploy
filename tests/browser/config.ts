// What the browser tests run against: settings from the environment, the example sites
// they start, and reading the Cailville sites and a site's manifest.

import { existsSync, readFileSync } from "fs";
import path from "path";
import { fileURLToPath } from "url";
import type { CommunitySite, Example, Manifest, TabSettings } from "./types";

/** The repository root. */
export const ROOT: string = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

/** Where screenshots and the built test sites go. */
export const OUT_DIR: string = path.join(ROOT, ".nsdeploy", "cailville-browser-test");

/** Whether to run on a real LLM, with $OPENAI_API_KEY, instead of nsdeploy's mock. */
export const REAL_LLM: boolean = Boolean(process.env.TEST_REAL_LLM);

/** Whether to call You.com's real MCP search instead of mocking it. */
export const REAL_MCP: boolean = Boolean(process.env.TEST_REAL_MCP);

/** How long one site's run may take. */
export const SITE_TIMEOUT_MS: number = REAL_LLM ? 600000 : 180000;

/** The model a real LLM run uses, a small one to keep the cost down. TEST_MODEL picks another. */
export const MODEL: string | undefined = REAL_LLM ? process.env.TEST_MODEL || "gpt-5.4-mini" : process.env.TEST_MODEL;

/**
 * The most agents one query may run on the mock. The sites' own limit is 48, but the
 * mock calls every tool, so the site tests lift it to check that every agent runs.
 */
export const MOCK_AGENT_LIMIT: number = 1000;

/** The airline example's address. */
export const AIRLINE: string = "http://127.0.0.1:8192";

/** The travel agent system, which calls You.com's MCP server through its /ext-mcp proxy. */
export const MCP_SITE: string = "8120";

/**
 * The airline, the travel agency linked to it with --link as the README does it, the
 * travel agent system, and a travel agency that doesn't define the airline, so the
 * browser asks for a link.
 */
export const EXAMPLES: readonly Example[] = [
  { hocon: "examples/link_demo_airline.hocon", port: 8192, args: [], peers: [] },
  {
    hocon: "examples/link_demo_travel_agency.hocon", port: 8191,
    args: ["--link", `link_demo_airline=${AIRLINE}/link_demo_airline`], peers: ["8192"],
  },
  { hocon: "examples/travel_agent_system.hocon", port: 8120, args: [], peers: [] },
  { hocon: "tests/browser/fixtures/open_link_travel_agency.hocon", port: 8193, args: [], peers: [] },
];

/** Whether a site serves its manifest on this port. */
export const isUp = async (port: number): Promise<boolean> => {
  try {
    return (await fetch(`http://127.0.0.1:${port}/agent-manifest.json`)).ok;
  } catch {
    return false;
  }
};

/** The Cailville sites, from the local community.json once a site is added, as the launcher reads it, else the base. */
export const cailvilleSites = (): CommunitySite[] => {
  const active = path.join(ROOT, "cailville", "community.json");
  const file = existsSync(active) ? active : path.join(ROOT, "cailville", "community.base.json");
  return JSON.parse(readFileSync(file, "utf8")).sites;
};

/** Fetches a site's manifest. */
export const fetchManifest = async (port: string): Promise<Manifest> =>
  (await fetch(`http://127.0.0.1:${port}/agent-manifest.json`)).json();

/**
 * The tab settings a run uses: on a real LLM, $OPENAI_API_KEY and the model; with
 * TEST_MODEL on the mock, just the model. Undefined leaves the tab as a new visitor's.
 */
export const defaultTabSettings = (): TabSettings | undefined => {
  if (REAL_LLM) return { key: process.env.OPENAI_API_KEY || "", router: "", model: MODEL || "" };
  if (MODEL) return { key: "", router: "", model: MODEL };
  return undefined;
};
