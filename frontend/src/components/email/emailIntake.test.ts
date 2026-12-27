import { describe, expect, it } from 'vitest';
import { senderLabelError, senderValueError } from './allowedSenderRules';
import { emailFiles, emailOutcome, replyStatus } from './emailLogFormatting';
describe('allowed sender validation', () => {
  it.each(['team@example.org', 'team+reports@lab.example.org'])('accepts %s', (value) => expect(senderValueError(value)).toBeNull());
  it.each(['', 'team', 'team@@example.org', 'team@localhost', 'team @example.org', 'team@-example.org', 'example.org', '@example.org', 'lab.example.org'])('rejects %s', (value) => expect(senderValueError(value)).toBeTruthy());
  it('limits addresses', () => expect(senderValueError(`${'x'.repeat(65)}@example.org`)).toBeTruthy());
  it.each(['', 'team@example.org', 'a'.repeat(61), 'team\nname'])('rejects invalid label %s', (value) => expect(senderLabelError(value)).toBeTruthy());
  it('allows a team label', () => expect(senderLabelError(' Flow core team ')).toBeNull());
});
describe('email log wording', () => {
  it.each([['processed', 'Handled'], ['unknown_sender', 'Dropped: sender not on the list'], ['sender_not_verified', 'Dropped: sender could not be confirmed'], ['rate_limited', 'Dropped: too many emails in an hour'], ['no_pdf', 'No PDF attached'], ['too_large', 'Email too large to open'], ['auto_reply_ignored', 'Ignored: automatic reply'], ['error', 'Could not be handled'], ['future_value', 'future_value']])('labels %s', (value, label) => expect(emailOutcome(value)).toBe(label));
  it.each([['none', 'None'], ['pending', 'Waiting to send'], ['sent', 'Sent'], ['failed', 'Not sent']])('labels reply %s', (value, label) => expect(replyStatus(value)).toBe(label));
  it('describes mixed attachment outcomes and omits zeros', () => expect(emailFiles({ file_count: 3, files_loaded: 1, files_held: 1, files_refused: 1, files_skipped: 0 })).toBe('3 attachments: 1 loaded, 1 held, 1 refused'));
  it('describes a single attachment', () => expect(emailFiles({ file_count: 1, files_loaded: 1, files_held: 0, files_refused: 0, files_skipped: 0 })).toBe('1 attachment: loaded'));
  it('describes empty email', () => expect(emailFiles({ file_count: 0, files_loaded: 0, files_held: 0, files_refused: 0, files_skipped: 0 })).toBe('No attachments'));
});
