// Runs once before the browser tests: builds the runtime the sites serve, and starts the
// example sites the tests use. Cailville itself is started by hand (see the README).
// Returns the teardown, which stops the sites it started.

import { execFileSync, spawn, type ChildProcess } from "child_process";
import { existsSync, mkdirSync, rmSync } from "fs";
import path from "path";
import { EXAMPLES, OUT_DIR, REAL_LLM, ROOT, isUp } from "./support";

/** The TS package the runtime is built from. */
const PACKAGE: string = "@cognizant-ai-lab/neuro-san";

/** The folder that builds the runtime from the TS package. */
const RUNTIME_BUILD: string = path.join(ROOT, "runtime-build");

/** The TS package version installed in runtime-build, or undefined if it doesn't match the lock. */
const installedVersion = (): string | undefined => {
  try {
    const out = execFileSync("npm", ["ls", PACKAGE, "--json"], { cwd: RUNTIME_BUILD, encoding: "utf8" });
    return JSON.parse(out).dependencies?.[PACKAGE]?.version || "";
  } catch {
    return undefined;
  }
};

/**
 * Installs what runtime-build/package.json and its lock pin, if what's installed doesn't
 * match, then builds the runtime the sites serve from it.
 */
const buildRuntime = (): void => {
  if (installedVersion() === undefined) {
    console.log(`Installing ${PACKAGE} with npm ci.`);
    execFileSync("npm", ["ci"], { cwd: RUNTIME_BUILD, stdio: "inherit" });
  }
  execFileSync("npm", ["run", "build"], { cwd: RUNTIME_BUILD, stdio: "ignore" });
  console.log(`Testing ${PACKAGE} ${installedVersion()}, as runtime-build pins it.`);
};

/**
 * Starts each example site, the way the README does. Each one's built site and editable
 * source go under the test's own folder, emptied first, so a link saved by an earlier
 * run is gone and nothing is written next to the examples' HOCONs.
 */
const startExamples = async (): Promise<ChildProcess[]> => {
  const python = [".venv", "venv"].map((dir) => path.join(ROOT, dir, "bin", "python")).find((p) => existsSync(p)) || "python3";
  const started: ChildProcess[] = [];
  for (const example of EXAMPLES) {
    const name = path.basename(example.hocon, ".hocon");
    if (await isUp(example.port)) throw new Error(`Stop whatever is on :${example.port}, the test needs it for ${name}.`);
    const out = path.join(OUT_DIR, name);
    const source = path.join(OUT_DIR, `${name}-source`);
    for (const dir of [out, source]) rmSync(dir, { recursive: true, force: true });
    const args = ["-m", "nsdeploy", example.hocon, "--port", String(example.port), "--out", out, "--site-dir", source,
                  ...example.args];
    // nsdeploy only runs on its mock LLM with --mock-llm. A real LLM run uses the BYOK router.
    if (!REAL_LLM) args.push("--mock-llm");
    started.push(spawn(python, args, { cwd: ROOT, stdio: "ignore" }));
  }
  for (const example of EXAMPLES) {
    const deadline = Date.now() + 120000;
    while (!(await isUp(example.port))) {
      if (Date.now() > deadline) throw new Error(`${example.hocon} did not start on :${example.port}`);
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  }
  return started;
};

/** Builds the runtime and starts the examples. Returns the teardown that stops them. */
const globalSetup = async (): Promise<() => void> => {
  if (REAL_LLM && !process.env.OPENAI_API_KEY) throw new Error("TEST_REAL_LLM needs OPENAI_API_KEY.");
  mkdirSync(OUT_DIR, { recursive: true });
  buildRuntime();
  const started = await startExamples();
  // SIGINT, as Ctrl-C would, so each site also stops the MCP hosts it started.
  return () => { for (const child of started) child.kill("SIGINT"); };
};

export default globalSetup;
