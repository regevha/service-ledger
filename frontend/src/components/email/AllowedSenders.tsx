import { useLayoutEffect, useRef, useState } from 'react';
import { useAsyncEffect } from '../../hooks/useAsyncEffect';
import { ApiError } from '../../api/http';
import { addAllowedSender, changeAllowedSender, listAllowedSenders, removeAllowedSender, type AllowedSender } from '../../api/emailIntake';
import { showToast } from '../../toast';
import { senderLabelError, senderValueError } from './allowedSenderRules';

export function AllowedSenders() {
  const [rows, setRows] = useState<AllowedSender[]>([]);
  const [error, setError] = useState('');
  const [nonce, setNonce] = useState(0);
  const [form, setForm] = useState<'add' | AllowedSender | null>(null);
  const [removing, setRemoving] = useState<AllowedSender | null>(null);
  const [busy, setBusy] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const formTrigger = useRef<HTMLButtonElement>(null);
  const { loading } = useAsyncEffect(async (isCancelled) => {
    try {
      const items = await listAllowedSenders();
      if (!isCancelled()) { setRows(items); setError(''); }
    } catch {
      if (!isCancelled()) setError('Could not load the allowed senders. Check your connection and try again.');
    }
  }, [nonce], 'Could not load the allowed senders.');
  function closeForm() {
    setForm(null);
    requestAnimationFrame(() => formTrigger.current?.focus({ preventScroll: true }));
  }
  async function remove() {
    if (!removing || busy) return;
    setBusy(true);
    try {
      await removeAllowedSender(removing.id).catch((e: unknown) => { if (!(e instanceof ApiError && e.status === 404)) throw e; });
      setRows((items) => items.filter((row) => row.id !== removing.id));
      showToast('Sender removed');
      heading.current?.focus();
    } catch { setError('Could not remove the sender. Check your connection and try again.'); }
    finally { setBusy(false); setRemoving(null); }
  }
  return <>
    <header className="ei-panel-heading">
      <h2 ref={heading} tabIndex={-1}>Allowed senders</h2>
      {!(error && !rows.length) && <button className="btn small primary" disabled={loading || busy} onClick={(event) => { formTrigger.current = event.currentTarget; setRemoving(null); setForm('add'); }}>Add a sender</button>}
      <p>Mail from unapproved senders is dropped without a reply.</p>
    </header>
    {error && <div className="banner banner-crit" role="alert">{error} <button className="btn small" onClick={() => setNonce((n) => n + 1)}>Try again</button></div>}
    {form && <SenderForm key={form === 'add' ? 'add' : form.id} entry={form === 'add' ? undefined : form} onCancel={closeForm} onSaved={(row) => {
      setRows((items) => [...items.filter((item) => item.id !== row.id), row].sort((a, b) => a.value.localeCompare(b.value)));
      closeForm();
    }} />}
    {removing && <div className="banner banner-crit" role="alertdialog" aria-label="Confirm remove sender" onKeyDown={(e) => { if (e.key === 'Escape' && !busy) setRemoving(null); }}>
      Remove <strong>{removing.value}</strong> ({removing.label})? New mail from this address will be dropped. Existing reports stay available.
      <div className="ei-actions"><button className="btn small danger solid" disabled={busy} onClick={() => void remove()}>{busy ? 'Removing…' : 'Confirm remove'}</button><button autoFocus className="btn small" disabled={busy} onClick={() => setRemoving(null)}>Cancel</button></div>
    </div>}
    {loading ? <p role="status">Loading allowed senders…</p> : !rows.length ? !error && <p className="hint-text">No allowed senders yet.</p> :
      <div className="trend-table-wrap" tabIndex={0} role="region" aria-label="Allowed senders"><table className="trend-table ei-table"><caption className="sr-only">Allowed email addresses</caption>
        <thead><tr>{['Email address', 'Team or role', 'Receipts', 'Added', 'Actions'].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={row.id}>
          <td data-label="Email address"><span className="ei-addr">{row.value}</span></td>
          <td data-label="Team or role">{row.label}</td>
          <td data-label="Receipts">
            <span className="ei-chip" data-tone={row.send_receipts && !row.receipts_opted_out ? 'good' : 'neutral'}>
              {row.send_receipts && !row.receipts_opted_out ? 'On' : 'Off'}
            </span>
            {row.receipts_opted_out && <span className="ei-sub">Sender unsubscribed</span>}
          </td>
          <td data-label="Added"><time dateTime={row.created_at}>{new Date(row.created_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}</time></td>
          <td data-label="Actions"><div className="ei-actions"><button className="btn small" disabled={busy} aria-label={`Edit ${row.value}`} onClick={(event) => { formTrigger.current = event.currentTarget; setRemoving(null); setForm(row); }}>Edit</button><button className="btn small danger" disabled={busy} aria-label={`Remove ${row.value}`} onClick={() => { setForm(null); setRemoving(row); }}>Remove</button></div></td>
        </tr>)}</tbody></table></div>}
  </>;
}

function SenderForm({ entry, onCancel, onSaved }: { entry?: AllowedSender; onCancel: () => void; onSaved: (row: AllowedSender) => void }) {
  const [value, setValue] = useState(entry?.value ?? '');
  const [label, setLabel] = useState(entry?.label ?? '');
  const [valueError, setValueError] = useState<string | null>(null);
  const [labelError, setLabelError] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [sendReceipts, setSendReceipts] = useState(entry?.send_receipts ?? true);
  const [busy, setBusy] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const valueInput = useRef<HTMLInputElement>(null);
  const labelInput = useRef<HTMLInputElement>(null);
  const unchanged = entry && label.trim() === entry.label && sendReceipts === entry.send_receipts;
  const optedOut = entry?.receipts_opted_out ?? false;
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const mobile = window.matchMedia('(max-width: 620px), (pointer: coarse)').matches;
    const first = mobile ? titleRef.current : entry ? labelInput.current : valueInput.current;
    first?.setAttribute('autofocus', '');
    dialog.showModal();
    return () => {
      dialog.close();
      first?.removeAttribute('autofocus');
    };
  }, [entry]);

  async function save() {
    if (busy || unchanged) return;
    const badValue = entry ? null : senderValueError(value);
    const badLabel = senderLabelError(label);
    setValueError(badValue); setLabelError(badLabel); setError('');
    if (badValue || badLabel) { (badValue ? valueInput : labelInput).current?.focus(); return; }
    const settings = { label: label.trim(), send_receipts: sendReceipts };
    setBusy(true);
    try {
      const row = entry
        ? await changeAllowedSender(entry.id, settings)
        : await addAllowedSender({ kind: 'address', value: value.trim().toLowerCase(), ...settings });
      showToast(entry ? 'Sender updated' : 'Sender added'); onSaved(row);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && !entry) {
        setValueError(e.message);
        requestAnimationFrame(() => valueInput.current?.focus());
      }
      else setError(e instanceof ApiError && e.status === 422 ? e.message : 'Could not save the sender. Try again.');
    } finally { setBusy(false); }
  }
  return <dialog ref={dialogRef} className="ei-sender-dialog" aria-labelledby="sender-dialog-title"
    onCancel={(event) => { event.preventDefault(); if (!busy) onCancel(); }}>
    <form className="ei-sender-form" noValidate onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <header className="ei-sender-header">
        <h2 ref={titleRef} id="sender-dialog-title" tabIndex={-1}>{entry ? 'Edit sender' : 'Add sender'}</h2>
        {entry && <p className="ei-addr">{entry.value}</p>}
      </header>
      <div className="ei-sender-fields">
        {!entry && <div className="ei-sender-field">
          <label htmlFor="sender-email">Email address</label>
          <input id="sender-email" ref={valueInput} type="email" inputMode="email" autoCapitalize="none" autoComplete="off" spellCheck={false}
            disabled={busy} value={value} placeholder="lab-team@example.org" aria-invalid={!!valueError}
            aria-describedby={valueError ? 'sender-value-error' : undefined}
            onChange={(event) => { setValue(event.target.value); setValueError(null); }} />
          {valueError && <p id="sender-value-error" className="ei-field-error">{valueError}</p>}
        </div>}
        <div className="ei-sender-field">
          <label htmlFor="sender-label">Team or role</label>
          <input id="sender-label" ref={labelInput} type="text" maxLength={60} disabled={busy} value={label} placeholder="Flow core team"
            aria-invalid={!!labelError} aria-describedby={labelError ? 'sender-label-error' : 'sender-label-help'}
            onChange={(event) => { setLabel(event.target.value); setLabelError(null); }} />
          {labelError ? <p id="sender-label-error" className="ei-field-error">{labelError}</p>
            : <p id="sender-label-help" className="ei-sub">{entry ? 'Applies to future reports.' : 'This team or role appears on reports from this sender.'}</p>}
        </div>
        <label className="ei-switch ei-sender-receipts">
          <input type="checkbox" role="switch" aria-labelledby="sender-receipts-label" aria-describedby="sender-receipts-help"
            disabled={busy || optedOut} checked={sendReceipts && !optedOut} onChange={(event) => setSendReceipts(event.target.checked)} />
          <span className="ei-switch-track" aria-hidden="true" />
          <span>
            <span id="sender-receipts-label">Send automatic receipts</span>
            <span id="sender-receipts-help" className="ei-sub">
              {optedOut ? 'This sender turned off receipts.' : sendReceipts ? 'Email the outcome back to this sender.' : 'Reports still come through. No receipts are sent.'}
            </span>
          </span>
        </label>
        {error && <div className="banner banner-crit" role="alert">{error}</div>}
      </div>
      <footer className="ei-sender-actions">
        <button className="btn" type="button" disabled={busy} onClick={onCancel}>Cancel</button>
        <button className="btn primary" type="submit" disabled={busy || unchanged}>
          {busy ? 'Saving…' : entry ? 'Save changes' : 'Add sender'}
        </button>
      </footer>
    </form>
  </dialog>;
}
