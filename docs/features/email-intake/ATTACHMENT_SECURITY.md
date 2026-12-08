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
   A name ends at any PDF white-space byte (NUL, TAB, LF, FF, CR, SP) or a delimiter. NUL is white space to a
   viewer but pypdf keeps it inside the name token (and glues the next characters on), so the raw scan ends names
   at NUL and the object walk cuts names at the first NUL (`/JavaScript<NUL>/JS<NUL>(code)` and `/EF<NUL>5` are
   refused). `#xx` escapes are decoded first.
   A file is also refused (`damaged_object`) when pypdf could not parse a whole dictionary and kept only part of it
   (a key without a value, a key that is not a name, the same key twice), in plain objects and in object streams:
   the walk would not see the rest, and a lenient viewer might. Non-strict pypdf only logs these, so after opening
   the file the check clears pypdf's object cache and reads every object again with `strict` on, where they raise
   (independent of logging configuration and of threads), then goes back to lenient reads for the page tree. A
   stream without `/Length` or `endstream` is refused too (it was before). A `/Type` or `/S` key with a NUL after it is read
   as the key (`/S<NUL> /GoTo` is a plain jump).
   `Authentication-Results` comments are stripped as RFC 5322 comments (nesting, `\(` and `\)`); unbalanced
   parentheses or quotes in the trusted server's header count as a failed verification. Quoted strings are never
   read for properties (`header.d`, `smtp.mailfrom`); the first occurrence of a property wins.
6. Relevance check without a model call; unsure files wait in the held list.
7. Held files are served as an attachment only (`Content-Disposition: attachment`, `nosniff`, `no-store`; there is no
   `inline` option and no in-browser PDF view); the stored name is a random UUID. The admin judges a held file from page
   images rendered in the sandbox (see below), never by opening the PDF.
8. Replies go to allowed senders only, are built from stored rows, and escape file names.

## Sandboxed PDF check and text read

The poller never parses an attachment with pypdf. `services/pdf_sandbox.py` runs `app/tools/pdf_check_child.py`
(`check_pdf`, then `extract_text` only when the file is ok) in a child process and reads back one JSON answer.
The poller then uses the child's text for the receipt hint, the relevance rule, the work-order number, the page
count and the Hebrew check, so it does not read the stored PDF itself. This covers the API container's manual poll
route and the scheduled poll job (the API image).

- **Environment, directory, arguments:** the environment is an allow list of one entry (`LC_ALL`), the working
  directory is a fresh empty directory removed afterwards, and the arguments hold only numbers and the backend path.
  None of them holds a secret. The child never calls `get_settings`, reads no `.env`, and has no database,
  network or file-write code; `max_bytes` is passed in as an argument.
- **What the child could still reach:** a child running as the same user could read `/proc/<parent pid>/environ`
  (the parent's mailbox secrets and database URL) and the parent's files, and use the network. This is closed only
  when the runner can use `unshare --user --map-root-user --net`: the runner tries that first, then `--net` alone,
  then nothing, and logs which one is in use (once, at INFO). A test shows the child cannot read the parent's
  `environ` under the user-namespace variant. **By default on Azure Container Apps this is expected to be not
  enforced** (user namespaces are usually off in the container); it has not been tried there. Where it is not
  enforced, the protection is the limits, the timeout and the empty environment, not isolation from the parent.
- **Limits:** the child lowers its own OOM-kill priority, then sets CPU time, address space (default 384 MiB; the
  service PDFs tested ran at 96 MiB and failed at 64 MiB), open files and file size (0) before it imports pypdf
  (`PDF_SANDBOX_*` settings). It does not use `preexec_fn`, because the poller also runs in an API thread pool. A
  child cannot raise a hard limit again.
- **Timeout:** the parent kills the child and its process group after `PDF_SANDBOX_TIMEOUT_SECONDS` and always reaps it.
  Each file can take up to that timeout, so a poll with many bad files can take several minutes in the worst case.
- **Fails closed:** a timeout, crash, signal, non-zero exit, an answer over `PDF_SANDBOX_MAX_OUTPUT_BYTES`, an answer
  that is not exactly the expected JSON, an unknown status, or a failure to start gives the file outcome `refused`
  with reason `check_failed`, never `ok`. A run of them shows in the email log apart from files that failed a rule.
  The reply says "This PDF could not be checked safely." The child's output and stderr are never logged beyond their length.
- **Linux only:** the limits need Linux (WSL, CI and Azure are). Elsewhere no PDF is parsed and every email PDF is
  refused as `check_failed`, with one ERROR log per process.
- **Held-page preview (SL-131):** `GET /email-intake/held/{id}/pages/{n}` reads the held file and calls
  `pdf_sandbox.render_page`, which runs `app/tools/pdf_render_child.py` (pdfium, Pillow) in the same kind of child: PDF
  bytes on stdin, no path, empty environment and directory, the limits set before pdfium is imported, PNG on stdout. The
  API process never opens the PDF with pdfium. The parent accepts at most `PDF_SANDBOX_MAX_IMAGE_BYTES` (16 MiB) and only
  output with a PNG signature, a sane IHDR (pixels within `MAX_RENDER_PIXELS`) and an IEND trailer, without decoding it.
  A page beyond the last is 404 "Page not found."; any child failure, timeout, oversize or non-PNG output is 422
  "Could not preview this PDF." Rendering has its own memory limit, `PDF_SANDBOX_RENDER_MEMORY_BYTES` (default 1 GiB;
  measured: the largest page the cap allows, 25 million pixels, needs about 250 MiB, and a render fails below roughly
  224 MiB), because the 384 MiB check limit leaves too little headroom for image-heavy pages. At most
  `PDF_SANDBOX_MAX_CONCURRENT` (2) children run at once, per process, with separate pools for checks and for page previews (so previews cannot starve the intake check); a request that waits
  longer than twice the timeout for a slot fails closed (`busy`). A file that cannot be previewed can only be deleted.
- **Still in-process:** web upload, the worker's later read of an accepted file, and the held-release route
  (`routers/email_intake.py` reads the held file and runs `extract_text` and `translation_gate` in the API process).

## Not covered yet

- A real malware scanner (AC-33).
- Web upload, the worker's later read and the held-release route still parse PDFs in the
  app or worker process; only the email poller's check and text read are sandboxed (see the section above).
- Fillable vendor PDFs with form JavaScript are refused as `unsafe_pdf`; the open decision is
  to hold them for an admin instead.
