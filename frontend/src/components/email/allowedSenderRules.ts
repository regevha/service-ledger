export function senderValueError(raw: string): string | null {
  const value = raw.trim().toLowerCase();
  if (!value) return 'Type the email address.';
  if (value.length > 254) return 'This address is too long. Check it is one address.';
  const domain = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i;
  const parts = value.split('@');
  return parts.length === 2 && parts[0].length <= 64 && /^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+$/i.test(parts[0]) && domain.test(parts[1])
    ? null : 'This does not look like an email address. Check it has one @ and a domain, for example lab-team@example.org.';
}
export function senderLabelError(raw: string): string | null {
  const label = raw.trim();
  if (!label) return 'Type a team or role, for example Flow core team.';
  if (label.length > 60) return 'Keep the team or role to 60 characters or fewer.';
  if (label.includes('@')) return 'A team or role cannot contain @. Use a name such as Flow core team, not an address.';
  if ([...label].some((char) => char.charCodeAt(0) < 32 || (char.charCodeAt(0) >= 127 && char.charCodeAt(0) <= 159))) return 'Use a team or role without control characters.';
  return null;
}
