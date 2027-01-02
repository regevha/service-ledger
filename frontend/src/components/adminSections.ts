/**
 * The Admin tools, in three groups in this order (owner, #675), with one sentence each on what the tool is for.
 * Admin's home page of cards (SL-248), its menu beside a tool, and Help all read this list. BookitLab import will
 * sit second in Intake once its screen is built (#683). Templates and Instruments live only here (no top-bar or
 * bottom-bar tab of their own).
 */
export type AdminSection =
  | 'email' | 'translation-review' | 'accuracy' | 'templates' | 'instruments' | 'aliases' | 'export' | 'help' | 'about' | 'model-provider';

export type AdminTool = { id: AdminSection; label: string; text: string };

export const ADMIN_GROUPS: { id: string; label: string; items: AdminTool[] }[] = [
  {
    id: 'intake',
    label: 'Intake',
    items: [
      { id: 'email', label: 'Email intake', text: 'Shows the mailbox that receives service reports by email, and the files held back for a person to check.' },
      { id: 'translation-review', label: 'Translation review', text: 'Chooses whether a report in Hebrew shows its English translation for a check before it is read.' },
      { id: 'accuracy', label: 'Reading accuracy', text: 'Shows how much of each report was read right the first time, without a change at review.' },
    ],
  },
  {
    id: 'setup',
    label: 'Setup',
    items: [
      { id: 'templates', label: 'Templates', text: 'Sets what is read from each type of report, field by field.' },
      { id: 'instruments', label: 'Instruments', text: 'Lists the instruments you look after, with their models, manufacturers and places.' },
      { id: 'aliases', label: 'Field aliases', text: 'Groups field names that mean the same thing, so comparing templates can point out a possible match.' },
      { id: 'model-provider', label: 'Model provider', text: 'Chooses which local model reads reports and supports AI search; selecting a provider does not turn live calls on.' },
    ],
  },
  {
    id: 'general',
    label: 'General',
    items: [
      { id: 'export', label: 'Data export', text: 'Downloads the reports you choose as a CSV file for a spreadsheet.' },
      { id: 'help', label: 'Help', text: 'What each part of Admin is for, and how to report a problem.' },
      { id: 'about', label: 'About', text: 'Shows the app version and when it was built.' },
    ],
  },
];

/** The groups with Model provider only where it is switched on. */
export function adminGroups(providerEnabled: boolean) {
  return ADMIN_GROUPS.map((g) => ({ ...g, items: g.items.filter((i) => i.id !== 'model-provider' || providerEnabled) }));
}
