# Cailville browser tests

The Playwright tests in this directory open each site in headless Chromium, send its first sample query and check
the execution trace. Start Cailville on the mock LLM in one terminal and leave it running, then run the tests in
another. No key is needed. Run every command from the repository root.

`launch_all.sh` also starts a private Neuro-SAN studio from a `neuro-san-studio` checkout next to this repository
(`NSDEPLOY_PRIVATE_STUDIO_DIR` overrides the location). The studio runs on its own Python: the script uses
`../neuro-san-studio/.venv` or `../neuro-san-studio/venv` if either exists, else `NSDEPLOY_PRIVATE_STUDIO_PYTHON`,
else the `python3` on your `PATH`. nsdeploy's virtual environment does not have the studio's packages, so give
the studio its own venv once:

```bash
python3 -m venv ../neuro-san-studio/.venv
../neuro-san-studio/.venv/bin/pip install -r ../neuro-san-studio/requirements.txt
```

Then, with nsdeploy's own virtual environment set up and active in **both** terminals (the tests start their own
example sites with the `python3` on your `PATH`, unless nsdeploy has a `.venv` or `venv` of its own):

```bash
npm install
npx playwright install chromium # ~ 300MB download!
NSDEPLOY_MOCK_LLM=1 ./cailville/launch_all.sh   # terminal 1
npm run test:browser                             # terminal 2
```

Other runs:

```bash
npm run test:browser -- sites.spec.ts        # just the sites
npm run test:browser -- -g "Harbor Guide"    # just tests whose title matches
npm run test:browser -- --headed             # watch it in a visible browser
TEST_REAL_LLM=1 npm run test:browser -- running-turn.spec.ts  # OpenAI gpt-5.4-mini with $OPENAI_API_KEY, TEST_MODEL=<id> for another
TEST_REAL_MCP=1 npm run test:browser         # You.com's real MCP search instead of a mock
```

What they check:

- `sites.spec.ts`: every Cailville site, plus the airline (8192), the travel agency linked
  to it (8191) and the travel agent system (8120). The first sample query has to finish
  with no errors in the page or the trace. On the mock, every agent the front man can
  reach has to run.
- `user-says-no.spec.ts`: cancel a link and link through the prompt, on a travel agency
  that doesn't define the airline (8193), decline a contact, stop at the limit of 48
  agents, and no key for a real router.
- `mcp.spec.ts`: on 8120, an outside tool call works, and declining one keeps the page
  from contacting any outside MCP server.
- `running-turn.spec.ts`: on 8120, the chat shows what's happening, and guidance sent
  mid-turn steers it.

The tests start 8191, 8192, 8120 and 8193 themselves. A real LLM run skips the MCP and
user-says-no tests. Screenshots go to `.nsdeploy/cailville-browser-test/`. With the
original runtime (`USE_TS_PACKAGE=0 ./cailville/launch_all.sh`), 12 Cailville sites fail
at its limit of 48 agents per query.

The tests build the runtime from the TS package version [`runtime-build/package.json`](../../runtime-build/package.json)
pins. To test a new release, run `npm install @cognizant-ai-lab/neuro-san@<version>` in
`runtime-build/` first.

