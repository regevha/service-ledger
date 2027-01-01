"""Central settings object, loaded from environment / .env (see .env.example).

Every tunable named in the architecture spec (confidence thresholds, storage
location, the live-Claude switch) lives here rather than scattered through the
codebase, so §4/§12's open questions have exactly one place to answer them.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = (
        "postgresql+psycopg2://service_ledger:service_ledger_dev@localhost:5432/service_ledger"
    )

    attachment_storage_dir: str = "./storage/attachments"

    # Seed the demo fleet and the six report templates (seed_instruments, seed_templates) every time the API
    # starts. On (the default) for development, WSL and the tests. The Azure apps set it to false: a seed
    # re-inserts anything deleted, so deletions made in the app would be undone at every update, restart or
    # resume. Seeding is insert-only: it never overwrites or deletes a template. deploy.sh seeds once, at the first
    # deploy, with a separate job (docs: claude/handoff-no-seeding-on-azure-update.md).
    seed_on_startup: bool = True

    # One shared password in front of the whole app (HTTP Basic: any user name,
    # this password). Empty means no gate, as in development. When it is set it
    # must be long enough not to be guessed; see app/shared_password.py.
    shared_password: str = ""
    # Folder with the built frontend (npm run build -> frontend/dist). Empty
    # means the API does not serve the page (development uses the Vite server).
    frontend_dist_dir: str = ""
    # Extra browser origins allowed to call the API, comma separated. Only used when
    # the API serves the built frontend itself (FRONTEND_DIST_DIR set): the page and
    # the API then share one origin and no other site needs access, so the default
    # is none. Without FRONTEND_DIST_DIR (development) every origin is allowed.
    cors_allowed_origins: str = ""

    # Email intake is opt-in. Gmail uses a dedicated mailbox.
    email_intake_enabled: bool = False
    email_intake_local_no_auth: bool = False
    email_mailbox: Literal["folder", "imap", "gmail"] = "folder"
    email_sender: Literal["folder", "smtp", "gmail"] = "folder"
    email_fake_inbox_dir: str = "./storage/email/inbox"
    email_fake_outbox_dir: str = "./storage/email/outbox"
    email_intake_address: str = "intake@example.invalid"
    email_report_base_url: str = ""
    email_unsubscribe_base_url: str = ""
    email_trusted_authserv_id: str = ""
    email_max_message_bytes: int = 50 * 1024 * 1024
    email_max_pdfs_per_message: int = 10
    # Attachments that are not a readable type get one refused row each, up to this many per message.
    email_max_other_files_per_message: int = 10
    email_max_messages_per_sender_per_hour: int = 20
    email_log_retention_days: int = 90
    email_poll_interval_seconds: float = 60.0
    email_imap_host: str = "imap.gmail.com"
    email_imap_port: int = 993
    email_imap_folder: str = "INBOX"
    email_imap_trash_folder: str = "[Gmail]/Trash"
    email_smtp_host: str = "smtp.gmail.com"
    email_smtp_port: int = 465
    email_username: SecretStr = SecretStr("")
    email_app_password: SecretStr = SecretStr("")
    email_gmail_oauth: SecretStr = SecretStr("")

    @property
    def local_imap_without_password(self) -> bool:
        return (
            self.email_intake_enabled
            and self.email_mailbox in {"imap", "gmail"}
            and self.email_intake_local_no_auth
            and not self.shared_password
            and not self.frontend_dist_dir
        )

    @property
    def imap_intake_allowed(self) -> bool:
        return bool(self.shared_password) or self.local_imap_without_password

    @field_validator("email_max_message_bytes", "email_max_pdfs_per_message", "email_max_other_files_per_message",
                     "email_max_messages_per_sender_per_hour", "email_log_retention_days",
                     "email_poll_interval_seconds", "email_imap_port", "email_smtp_port")
    @classmethod
    def _positive_email_limit(cls, value):
        if value <= 0:
            raise ValueError("email limits must be positive")
        return value

    # Claude call debug log (docs: claude/proposal-debug-log.md). Off by default and
    # switched on only by the project owner, by this environment setting (never in the
    # app): "light" records each call without the prompt text or tool schema, "deep"
    # adds them. Documents are never stored, only their size and SHA-256. Files older
    # than `debug_claude_log_days` are deleted. Empty directory means a "debug-claude"
    # folder next to the attachments folder (so on the shared /data volume in Docker).
    debug_claude_log: str = ""
    debug_claude_log_dir: str = ""
    debug_claude_log_days: int = 7

    @field_validator("pdf_sandbox_timeout_seconds", "pdf_sandbox_cpu_seconds", "pdf_sandbox_memory_bytes",
                     "pdf_sandbox_max_open_files", "pdf_sandbox_max_output_bytes",
                     "pdf_sandbox_render_memory_bytes", "pdf_sandbox_max_image_bytes", "pdf_sandbox_max_concurrent")
    @classmethod
    def _positive_pdf_sandbox_limit(cls, value):
        if value <= 0:
            raise ValueError("PDF sandbox limits must be positive")
        return value

    @field_validator("always_on_worker_warn_hours")
    @classmethod
    def _warn_hours_positive(cls, value: float) -> float:
        # nan and inf pass a plain "<= 0" test, so check finiteness too.
        if not (0 < value < 24 * 365):
            raise ValueError("ALWAYS_ON_WORKER_WARN_HOURS must be greater than 0 and less than one year (8760)")
        return value

    @field_validator("min_image_long_side", "min_image_short_side", "max_image_long_side", "max_image_pixels_total")
    @classmethod
    def _positive_image_limit(cls, v: int) -> int:
        if v < 1:
            raise ValueError("image size limits must be at least 1 pixel")
        return v

    @field_validator("repeat_repair_window_days")
    @classmethod
    def _repeat_window_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("REPEAT_REPAIR_WINDOW_DAYS must be a whole number of at least 1")
        return value

    @field_validator("debug_claude_log_days")
    @classmethod
    def _debug_days_in_range(cls, value: int) -> int:
        if not 1 <= value <= 90:
            raise ValueError("DEBUG_CLAUDE_LOG_DAYS must be between 1 and 90")
        return value

    @field_validator("shared_password")
    @classmethod
    def _shared_password_not_trivial(cls, value: str) -> str:
        if value and len(value) < 12:
            raise ValueError("SHARED_PASSWORD must be at least 12 characters")
        return value

    # Spending limits on model-backed jobs, counted from the extraction_jobs table
    # (app/services/job_limits.py). A rolling 24 hours; 0 turns a limit off.
    daily_job_cap: int = 60
    max_failed_attempts_per_attachment: int = 3

    # Upload limits, checked before anything is written to disk. The Claude
    # API caps a whole request at about 32 MB and base64 adds a third on top
    # of the file, so a PDF over ~20 MB could never be sent; images have a
    # much smaller per-image limit (5 MB at the time of writing — check the
    # API docs if either changes).
    max_pdf_upload_bytes: int = 20 * 1024 * 1024
    # Sandboxed PDF check (services/pdf_sandbox.py): an email PDF is checked and its text read in a child process
    # with an empty environment and these limits. Wall-clock timeout (the child is killed), CPU seconds, address
    # space, open files, and the most stdout the parent will accept from the child. Read again by the held-page preview.
    pdf_sandbox_timeout_seconds: float = 20.0
    pdf_sandbox_cpu_seconds: int = 15
    pdf_sandbox_memory_bytes: int = 384 * 1024 * 1024
    pdf_sandbox_max_open_files: int = 64
    pdf_sandbox_max_output_bytes: int = 4 * 1024 * 1024
    # Sandboxed held-page preview (pdf_sandbox.render_page, tools/pdf_render_child.py): the page is rendered to PNG in
    # the same kind of child. Address space of a render child: pdfium plus Pillow need about 250 MiB for the largest
    # page bitmap allowed (MAX_RENDER_PIXELS, measured), so it has its own setting, default 1 GiB for pages that are
    # heavy on images. Most PNG bytes the parent accepts (default 16 MiB). Most children running at once, for the
    # preview and the check together (default 2), so a burst of requests cannot start dozens of large children.
    pdf_sandbox_render_memory_bytes: int = 1024 * 1024 * 1024
    pdf_sandbox_max_image_bytes: int = 16 * 1024 * 1024
    pdf_sandbox_max_concurrent: int = 2
    max_image_upload_bytes: int = 5 * 1024 * 1024
    # Photos on a report (docs/features/report-photos, services/report_photos.py). false hides the feature: the photo
    # endpoints answer 404 and the screens hide it; stored photos and their rows are kept. Default true.
    report_photos_enabled: bool = True
    # Most bytes of stored photos on one report: the sum of the stored (re-encoded) photos, thumbnails not counted.
    # A photo that would take a report over it is refused with 409 (AC-24). Default 10 MB.
    report_photos_max_total_bytes: int = 10 * 1024 * 1024
    # Most pixels a photo may have before it is decoded (width x height, read from the header). Lower than
    # max_image_pixels_total because a PNG or WebP decodes at full size: 25 MP keeps one upload's memory near
    # 100 MB. The browser always sends 2000 px or less (4 MP). The lower of the two limits applies. Default 25 MP.
    report_photos_max_pixels: int = 25_000_000

    @field_validator("report_photos_max_total_bytes")
    @classmethod
    def _positive_photo_total(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("REPORT_PHOTOS_MAX_TOTAL_BYTES must be positive")
        return value

    @field_validator("report_photos_max_pixels")
    @classmethod
    def _positive_photo_pixels(cls, value: int) -> int:
        if value < 1:
            raise ValueError("REPORT_PHOTOS_MAX_PIXELS must be at least 1 pixel")
        return value

    # Image size in pixels (services/image_size.py). Too small to be a report: refused at upload. Larger than
    # max_image_long_side: shrunk, only the copy sent to the model (the stored original is untouched).
    # Above max_image_pixels_total: refused, to protect the server while decoding. Starting values, to tune on real files.
    min_image_long_side: int = 600
    min_image_short_side: int = 300
    max_image_long_side: int = 2000
    max_image_pixels_total: int = 100_000_000
    max_html_upload_bytes: int = 5 * 1024 * 1024
    # Free keyword check on an HTML report's text before any model call
    # (services/report_keywords.py). Starting values: tune them on real files.
    report_keyword_min_score: int = 4
    report_min_text_chars: int = 80
    # PDF copy of an HTML report for the review view, made with headless Chromium (services/html_pdf.py).
    # Empty path: Playwright's own installed Chromium. Without any Chromium the text view is shown instead.
    html_pdf_chromium_path: str = ""
    html_pdf_timeout_seconds: int = 30
    # Run Chromium without its own sandbox (only if the container forbids it; scripts and network stay off).
    html_pdf_no_sandbox: bool = False

    # §4: fields below this confidence are flagged for mandatory review.
    field_confidence_threshold: float = 0.7
    # §12 open question, defaulted here: classification gets its own (stricter)
    # threshold because a wrong report-type guess is the costliest failure in
    # the pipeline, not just another field.
    classification_confidence_threshold: float = 0.85

    # §3: "a single background worker process, polling a job table in
    # Postgres." How often app.worker checks for a new pending row when it
    # finds none — short enough that a technician waiting on the review
    # screen (§4/§6) doesn't notice the poll itself as added latency, long
    # enough not to hammer Postgres with an empty SELECT in the common case
    # (nothing pending) at single-user scale.
    worker_poll_interval_seconds: float = 0.5
    # The name this worker writes on the jobs it claims; only the named worker can beat or finish them.
    # Default empty: hostname-pid. If set, it must differ for every worker process.
    worker_id: str = ""
    # A worker marks the job it is running as alive this often; a job in progress
    # with no beat for worker_stale_after_seconds is treated as orphaned.
    worker_heartbeat_interval_seconds: float = 15.0
    worker_stale_after_seconds: float = 120.0
    # How often a running worker looks for orphaned jobs (not just at startup).
    worker_recovery_interval_seconds: float = 60.0
    # Finished jobs older than this many days are deleted, except the newest finished job of
    # each kind per document (job_queue.prune_finished_jobs). 0 keeps everything. Kept above
    # the 24 hour windows the job caps count over.
    job_retention_days: int = 90  # D-4 / D-10
    # Repeat repair flag (docs/features/repeat-repair-flag, R-2): a later finalized repair on the same
    # instrument that matches an earlier one is a repeat repair when its start (fault noticed date, else
    # report date) is at most this many days after the earlier repair's report date. Default 365 (one
    # year); a whole number of at least 1, else the app refuses to start.
    repeat_repair_window_days: int = 365
    # BookitLab usage (docs/features/bookit-usage, R-4): the reservation `Status` values that are not use,
    # comma separated; each value is trimmed, blanks are dropped, and they are compared ignoring case. Every
    # other status counts as use. Default: cancelled, rejected and no-show spellings. Read as a set through
    # bookit_not_counted_status_set; services take it as an argument.
    bookit_not_counted_statuses: str = "Cancelled,Canceled,Rejected,No Show,No-Show,NoShow"
    worker_retention_interval_seconds: float = 3600.0

    # On-demand worker (`python -m app.worker --once`): instead of one process polling
    # forever, a run is started each time a job is queued, drains the queue, waits
    # worker_idle_exit_seconds for more (a classify is usually followed by an extract within
    # seconds, so this saves a cold start), and exits. Only one run works the queue at a
    # time (a Postgres advisory lock); a second run waits up to worker_run_lock_wait_seconds
    # for it, which closes the gap where the first run is just exiting as a job arrives.
    worker_idle_exit_seconds: float = 30.0
    worker_run_lock_wait_seconds: float = 10.0
    # A run stops claiming jobs after this long (0 = no limit), so the platform's run timeout
    # (1800 s for the Azure job) never cuts a job off half done. One job takes a few minutes at most.
    worker_max_run_seconds: float = 1500.0
    # What the API does after it queues a job. "none": nothing (the always-on worker polls).
    # "local": start `python -m app.worker --once` as a child process (dev and demo).
    # "azure_job": start the Azure Container Apps job named by azure_worker_job_id, using the
    # app's managed identity. Calls closer together than worker_trigger_min_interval_seconds
    # are merged: the run already started is alive for at least worker_idle_exit_seconds.
    worker_trigger: Literal["none", "local", "azure_job"] = "none"
    worker_trigger_min_interval_seconds: float = 3.0
    # Full Azure resource id of the worker job, /subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.App/jobs/<name>.
    azure_worker_job_id: str = ""

    # Warn (Admin screen, red notice) when the always-on worker (WORKER_MODE=app, python -m app.worker) has been up
    # continuously for more than this many hours: it bills around the clock. Never shown with the on-demand worker.
    always_on_worker_warn_hours: float = 24.0

    # Debug aid: before each live Claude call the job stops and the intake screen
    # shows the exact prompt; the person presses Send or Cancel. Off by default.
    view_prompts: bool = False

    use_live_claude: bool = False
    # Deprecated. Reject true instead of silently rerouting it to paid API.
    use_local_codex: bool = False

    @field_validator("use_local_codex")
    @classmethod
    def no_legacy_codex(cls, value: bool) -> bool:
        if value:
            raise ValueError("USE_LOCAL_CODEX is obsolete; configure the local model picker")
        return value
    # Set to one absolute, private path shared by the local API and worker to enable the picker.
    local_model_provider_file: Path | None = None
    # Configuring the picker or choosing a provider never enables outbound inference.
    local_model_live_calls: bool = False

    @field_validator("local_model_provider_file")
    @classmethod
    def absolute_provider_file(cls, value: Path | None) -> Path | None:
        if value is not None and not value.is_absolute():
            raise ValueError("LOCAL_MODEL_PROVIDER_FILE must be absolute")
        return value

    @property
    def model_provider(self) -> Literal["codex", "claude", "claude_cli"] | None:
        if self.local_model_provider_file is not None:
            from app.services.model_provider import saved_provider

            return saved_provider(self.local_model_provider_file)
        return "claude"

    @property
    def model_calls_enabled(self) -> bool:
        if self.local_model_provider_file is not None:
            return self.local_model_live_calls
        return self.use_live_claude

    # Absolute path of the Codex CLI program, for installs the automatic search
    # (services/model_provider.codex_executable) does not find.
    codex_executable: Path | None = None
    codex_timeout_seconds: float = 300.0
    # Recommended per task group when no model is saved in Admin > Model provider.
    codex_document_model: str = "gpt-6.1-terra"
    codex_search_model: str = "gpt-6-luna"
    # Replaces the level declared per task (model_provider.TASK_EFFORT) for every Codex task.
    codex_default_effort: str | None = None
    # Local development only: the signed-in Claude Code CLI (its own claude.ai sign-in; no
    # ANTHROPIC_* or CLAUDE_CODE_* variable is passed to it). These name the recommended tier
    # ("sonnet", "haiku"); the CLI runs that tier's newest model, and a job records the model
    # the CLI's reply named, or unknown.
    claude_cli_executable: Path | None = None
    claude_cli_timeout_seconds: float = 300.0
    claude_cli_document_model: str = "claude-sonnet-5-5"
    claude_cli_search_model: str = "claude-haiku-5-5"
    # Stub mode only (ignored when use_live_claude is true). On (the default):
    # extraction reads the PDF's own text (services/text_extraction.py) and
    # leaves what it cannot read empty at confidence 0; a document with no text
    # layer fails with a message asking for an API key. Off: extraction invents
    # plausible values per field type, for demos and the e2e fixtures (the
    # test suite and Playwright set it to false).
    stub_extract_from_text: bool = True
    anthropic_api_key: str = ""
    # Was a literal "claude-sonnet-5" duplicated separately inside both
    # classification.py's and extraction.py's messages.create() calls, with
    # no setting backing it despite this module's own docstring — a model
    # bump meant editing two files and hoping both were caught. One place now.
    anthropic_model: str = "claude-sonnet-5"
    # Explicit rather than relying on the SDK's undocumented defaults: the
    # client already retries connection errors/408/409/429/5xx internally
    # with backoff up to this count before classify()/extract() ever see an
    # exception (see services/errors.py for what happens after retries are
    # exhausted). A vision call over a multi-page PDF is slower than a
    # typical text call, hence the generous timeout.
    anthropic_timeout_seconds: float = 90.0
    anthropic_max_retries: int = 2
    # Output limit of one extract call. A template with long tables (labor, parts,
    # detector values) needs room: a cut-off answer is refused, not half-used.
    extract_max_tokens: int = 8192

    # Model-backed search (docs: claude/proposal-model-backed-search.md). When a plain-words question leaves
    # words the rules could not place, one small call to a cheap model turns it into filters. Off by default,
    # and only ever used when use_live_claude is also on. Failure, timeout or the daily cap fall back to the rules.
    search_model_enabled: bool = False
    anthropic_search_model: str = "claude-haiku-5-5"
    search_model_timeout_seconds: float = 15.0
    search_model_max_tokens: int = 400
    # Questions sent to the model per UTC day, all users together. 0 = no limit.
    search_model_daily_cap: int = 500

    # Hebrew translation (docs: claude/proposal-hebrew-translation.md). A
    # document counts as Hebrew when more than this share of its letters are
    # Hebrew. A full three-page form needs a lot of output, and a vision call
    # over it runs about a minute, hence the larger limits than classify/extract.
    hebrew_letter_threshold: float = 0.2
    translate_max_tokens: int = 16000
    translate_timeout_seconds: float = 240.0

    @model_validator(mode="after")
    def _idle_exit_covers_trigger_merging(self) -> "Settings":
        # Triggers closer together than worker_trigger_min_interval_seconds are merged; that is only safe
        # while a started run stays alive at least that long after its last job.
        if self.worker_idle_exit_seconds < self.worker_trigger_min_interval_seconds:
            raise ValueError("WORKER_IDLE_EXIT_SECONDS must be at least WORKER_TRIGGER_MIN_INTERVAL_SECONDS")
        return self

    @property
    def cors_origins(self) -> list[str]:
        if not self.frontend_dist_dir:
            return ["*"]
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip() and o.strip() != "*"]

    @property
    def bookit_not_counted_status_set(self) -> frozenset[str]:
        """BOOKIT_NOT_COUNTED_STATUSES as lower-case values, trimmed, blanks dropped."""
        return frozenset(v.strip().lower() for v in self.bookit_not_counted_statuses.split(",") if v.strip())

    @property
    def stub_mode_warning(self) -> str | None:
        """Said at startup by the API and the worker when no real model is used, so
        stand-in values are not mistaken for a reading of the document."""
        if self.model_calls_enabled:
            return None
        if self.stub_extract_from_text:
            extraction = (
                "extraction reads only the PDF's own text layer (what it cannot read stays empty, "
                "and a scan with no text layer fails)"
            )
        else:
            extraction = "extraction returns invented demo values (STUB_EXTRACT_FROM_TEXT is off)"
        return (
            "USE_LIVE_CLAUDE is off: documents are NOT read by the model. Classification is a "
            "stand-in that does not look at the content (the report type and instrument may be "
            f"wrong), {extraction}, and Hebrew documents cannot be translated. Set "
            "USE_LIVE_CLAUDE=true (and ANTHROPIC_API_KEY) for real use."
        )

    @property
    def attachment_storage_path(self) -> Path:
        path = Path(self.attachment_storage_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
