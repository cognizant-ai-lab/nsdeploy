// The shapes the browser tests read and pass around.

import type { Page } from "@playwright/test";

/** An example site the tests start themselves. */
export interface Example {
  /** The network's HOCON, relative to the repository root. */
  readonly hocon: string;
  /** The port it serves on. */
  readonly port: number;
  /** Extra nsdeploy arguments. */
  readonly args: readonly string[];
  /** Ports of the sites it has to call, so a link that doesn't work fails. */
  readonly peers: readonly string[];
}

/** A Cailville site, as the community map lists it. */
export interface CommunitySite {
  /** The site's name on the map. */
  readonly name: string;
  /** The port it serves on. */
  readonly port: number;
}

/** A site's published agent-manifest.json, the parts the tests read. */
export interface Manifest {
  /** The site's networks. The tests use the first. */
  readonly networks: readonly { readonly name: string; readonly sample_queries?: readonly string[] }[];
  /** The site's LLM routers. */
  readonly llm_router?: { readonly base_url?: string; readonly byok_router?: string };
}

/** A site's published network, the parts the tests read. */
export interface NetworkConfig {
  /** The network's agents and tools. */
  readonly tools: readonly { readonly name: string; readonly instructions?: string; readonly tools?: readonly unknown[] }[];
}

/** One event from a site's execution trace. */
export interface TraceEvent {
  /** start, update or end. */
  readonly phase: string;
  /** What the event is about, such as run, agent, model_call or remote_call. */
  readonly kind: string;
  /** How a step ended, such as ok, error or steered. */
  readonly status?: string;
  /** The host the agent ran on. */
  readonly origin?: string;
  /** The partner site a remote call went to. */
  readonly peerOrigin?: string;
  /** The URL an MCP call went to. */
  readonly url?: string;
  /** The tool's name. */
  readonly tool?: string;
  /** Text a model call streamed. */
  readonly streamChunk?: string;
  /** Where steering is: received or applied. */
  readonly state?: string;
  /** The network the event belongs to. */
  readonly network?: string;
  /** The agent the event belongs to. */
  readonly agent?: string;
  /** Whether a model call used the mock LLM. */
  readonly mock?: boolean;
  /** The start of a tool's result. */
  readonly preview?: string;
  /** An error's text. */
  readonly error?: string;
  /** The start of an MCP call's response. */
  readonly responsePreview?: string;
  /** Why a limit stopped the run. */
  readonly reason?: string;
}

/** How a test answers the prompts on a page. */
export interface Answers {
  /** A URL to link when the page asks for one, or "cancel". Without it, a link prompt fails the test. */
  readonly link?: string;
  /** Whether to allow partner sites or decline them. */
  readonly consent: "always" | "decline";
  /** Guidance to send while the front man's first model call is still running. */
  readonly steer?: string;
  /** The most agents one query may run. */
  readonly agentLimit?: number;
  /** Key, router and model to set in the tab's settings before the page loads. */
  readonly tab?: TabSettings;
  /** The chat should ask for a key instead of starting a run, so don't wait for one. */
  readonly expectKeyPrompt?: boolean;
  /** Called with the new page before it loads, to add a test's own mocks and listeners. */
  readonly prepare?: (page: Page) => Promise<void>;
}

/** What a visitor sets in the tab's AI model settings. Empty means not set. */
export interface TabSettings {
  /** The API key. */
  readonly key: string;
  /** The router's URL. */
  readonly router: string;
  /** The model's name. */
  readonly model: string;
}

/** What happened when a test opened a site and sent its query. */
export interface Run {
  /** How long it took. */
  readonly seconds: number;
  /** The site's execution trace. */
  readonly events: readonly TraceEvent[];
  /** Page errors, console errors and failed requests. */
  readonly errors: readonly string[];
  /** The title of each link prompt the page showed. */
  readonly links: readonly string[];
  /** How many partner contacts the test allowed. */
  readonly approvals: number;
  /** How many partner contacts the test declined. */
  readonly declines: number;
  /** Whether the run ended. */
  readonly finished: boolean;
  /** Requests to the site's BYOK router. */
  readonly routerRequests: number;
  /** Requests to any MCP server. */
  readonly mcpRequests: number;
  /** Requests to an MCP server outside the site: on another origin, or through its /ext-mcp proxy. */
  readonly outsideMcpRequests: number;
  /** Each text the chat's status line showed while the turn ran. */
  readonly statusTexts: readonly string[];
  /** Whether the status line was still there once the answer was. */
  readonly statusLeft: boolean;
  /** With answers.steer, whether it was sent during the model call. */
  readonly steered: boolean;
  /** The steering messages the chat shows. */
  readonly steeringMessages: number;
  /** The router requests that carried the steering. */
  readonly steeredRequests: number;
  /** Whether the chat asked for an API key after Send. */
  readonly keyPrompt: boolean;
}
