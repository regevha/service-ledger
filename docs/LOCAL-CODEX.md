# Local model provider setup (SL-214)

This is an opt-in local developer feature, not a production or Azure setting.
Use loopback-only API and UI bindings. Do not publish the Vite dev server
while a local provider file is set. The callback/proxy boundary rejects forwarded,
non-loopback and cross-site callers before rewriting Host; the API independently
checks those conditions. The local provider file must be absolute and shared by
the API and worker, in a privately accessible directory outside the Git checkout.

In a private local environment file configure:

- LOCAL_MODEL_PROVIDER_FILE: the absolute path to the provider-choice file.
- LOCAL_MODEL_LIVE_CALLS=false: the default. Sign-in and selection do not turn inference on.
- USE_LIVE_CLAUDE=false for local-picker testing; the production API uses its existing settings instead.
- ANTHROPIC_API_KEY only for the Claude API provider, entered privately and never committed.
- Keep the API key separate from the provider-choice file. Never copy it to a CLI environment.

Launch the API and worker using the existing local development instructions and synthetic
data. Open Admin > Setup > Model provider (visible only when local selection is available).
Keep VIEW_PROMPTS=false with the local picker until prompt approvals bind the selected
provider/model/reasoning across multi-step jobs. The CLI providers use their native accounts; sign in
outside ServiceLedger, and verify with the account owner that paid extra usage is disabled
if relying on included allowance. Sign-in readiness does not prove a successful model call
or guarantee a billing arrangement. Select provider, report/search models and optional
per-task overrides. Only then explicitly enable LOCAL_MODEL_LIVE_CALLS in the local
API and worker and restart them. Return it to false after testing. Azure must not set a
local provider path or the local live flag. USE_LOCAL_CODEX is obsolete and rejected.

The picker cannot increase or disable the server daily job limit: local values are
positive, at most the configured server cap, and never above 60. Invalid old zero or
oversized saved limits fall back to the effective server limit. Existing production
DAILY_JOB_CAP semantics are unchanged. Production Claude calls retain the configured
model and SDK default reasoning unless an explicit local picker rule is in use.

Recent calls show the provider, requested model, response-confirmed model (unknown
if not reported), actual reasoning selection, tokens where returned, and latency.
Do not interpret a sign-in status as live validation, or a CLI timeout as zero cost.
