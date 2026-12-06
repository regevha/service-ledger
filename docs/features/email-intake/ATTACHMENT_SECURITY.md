# Email intake: attachment types and what keeps them safe

An email and everything in it is hostile data. Intake reads only from allowed
senders and only PDFs; everything else is recorded and dropped.

## Attachment types

- The type is decided from the first bytes of the file (`services/attachment_types.py`).
  The file name and the declared content type decide nothing.
- Readable types today: PDF only. Anything else is refused with `unsupported_type`
  ("ServiceLedger reads PDF files only") before it is hashed, parsed, stored or counted.
- A file with PDF bytes whose declared type says something else (image, text, zip,
  html, message) is refused as `type_mismatch` (disguise or polyglot signal).
- Non-PDF attachments get one refused row each, at most `EMAIL_MAX_OTHER_FILES_PER_MESSAGE`
  (default 10) per message; the rest are only counted in `files_skipped`.
- To accept a new type later: add it to `SUPPORTED_TYPES` together with its own
  structural check and relevance path. Do not reuse the PDF rules.

## Layers that already exist (unchanged)

1. Sender allow list (individual addresses only); unknown senders are dropped silently.
2. On IMAP: DMARC/DKIM/SPF verdict from the trusted authserv-id is required.
3. Auto-replies, bounces and the intake address itself are ignored (no mail loops).
4. Message size, MIME part count, PDFs per message and messages per sender per hour are capped.
5. `check_pdf`: magic at byte 0, `%%EOF`, no encryption, page and object limits, time budget,
   no JavaScript, launch actions, embedded files, rich media, XFA or non-page `/OpenAction`.
   The byte scan for stream bodies and the receipt-hint patterns are linear in the file size
   (a regex that rescans per match can be made to run for hours on a crafted file and cannot be
   interrupted by the time budget).
6. Relevance check without a model call; unsure files wait in the held list.
7. Held files are served as an attachment with `nosniff`; the stored name is a random UUID.
8. Replies go to allowed senders only, are built from stored rows, and escape file names.

## Sandboxed PDF check and text read

The poller never parses an attachment with pypdf. `services/pdf_sandbox.py` runs `app/tools/pdf_check_child.py`
(`check_pdf`, then `extract_text` only when the file is ok) in a child process and reads back one JSON answer.

- **Environment:** an allow list of one entry (`LC_ALL`). No mailbox secret, database URL, API key or Key Vault name reaches the child.
- **Directory and code:** the working directory is a fresh empty directory, removed afterwards. The child never calls
  `get_settings`, reads no `.env`, and has no database, file-write or network code. `max_bytes` is passed in as an argument.
- **Limits:** the child sets its own CPU time, address space, open files and file size (0) before it imports pypdf
  (`PDF_SANDBOX_*` settings). It does not use `preexec_fn`, because the poller also runs in an API thread pool.
- **Timeout:** the parent kills the child and its process group after `PDF_SANDBOX_TIMEOUT_SECONDS` and always reaps it.
- **Fails closed:** a timeout, crash, signal, non-zero exit, an answer over `PDF_SANDBOX_MAX_OUTPUT_BYTES`, an answer
  that is not exactly the expected JSON, an unknown status, or a failure to start gives the file outcome `refused`
  with reason `check_failed`, never `ok`. A run of them shows in the email log apart from files that failed a rule.
  The reply says "This PDF could not be checked safely." The child's output and stderr are never logged beyond their length.
- **Linux only:** the limits need Linux (WSL, CI and Azure are). Elsewhere no PDF is parsed and every email PDF is
  refused as `check_failed`, with one ERROR log per process.
- **Network:** not enforced by default. The child has no credentials to send, but it is not cut off from the network.
  Where `unshare --net` works without extra privileges it runs with no network; otherwise it runs without (one INFO log
  per process). On Azure Container Apps this is expected to be "not enforced"; it has not been tried there.

## Not covered yet

- A real malware scanner (AC-33).
- Web upload and the worker's later read of an accepted file still parse the PDF in the app or worker process;
  only the email poller's check and text read are sandboxed (below).
- Fillable vendor PDFs with form JavaScript are refused as `unsafe_pdf`; the open decision is
  to hold them for an admin instead.
