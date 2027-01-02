/**
 * Admin > Help: one short page (owner, #675). What each Admin section is for, a sentence each, and how to report
 * a problem. No links to outside sites; each section name opens that section.
 */
const SECTIONS: { group: string; items: { id: string; label: string; text: string }[] }[] = [
  {
    group: 'Intake',
    items: [
      { id: 'email', label: 'Email intake', text: 'Shows the mailbox that receives service reports by email, and the files held back for a person to check.' },
      { id: 'translation-review', label: 'Translation review', text: 'Chooses whether a report in Hebrew shows its English translation for a check before it is read.' },
      { id: 'accuracy', label: 'Reading accuracy', text: 'Shows how much of each report was read right the first time, without a change at review.' },
    ],
  },
  {
    group: 'Setup',
    items: [
      { id: 'templates', label: 'Templates', text: 'Sets what is read from each type of report, field by field.' },
      { id: 'instruments', label: 'Instruments', text: 'Lists the instruments you look after, with their models, manufacturers and places.' },
      { id: 'aliases', label: 'Field aliases', text: 'Groups field names that mean the same thing, so comparing templates can point out a possible match.' },
      { id: 'model-provider', label: 'Model provider', text: 'Chooses which local model reads reports and supports AI search; selecting a provider does not turn live calls on.' },
    ],
  },
  {
    group: 'General',
    items: [
      { id: 'export', label: 'Data export', text: 'Downloads the reports you choose as a CSV file for a spreadsheet.' },
      { id: 'help', label: 'Help', text: 'This page.' },
      { id: 'about', label: 'About', text: 'Shows the app version and when it was built.' },
    ],
  },
];

export function AdminHelp({ onSection, providerEnabled = false }: { onSection: (s: string) => void; providerEnabled?: boolean }) {
  return (
    <section className="admin-card admin-help" data-testid="admin-help">
      <h1 className="admin-title">Help</h1>
      <p className="admin-lead">What each part of Admin is for.</p>
      {SECTIONS.map((group) => (
        <div key={group.group} className="admin-help-group">
          <h2 className="admin-help-heading">{group.group}</h2>
          <dl className="admin-help-list">
            {group.items.filter((item) => item.id !== 'model-provider' || providerEnabled).map((item) => (
              <div key={item.id} className="admin-help-item">
                <dt>
                  {item.id === 'help' ? (
                    item.label
                  ) : (
                    <button type="button" className="link-button" onClick={() => onSection(item.id)}>
                      {item.label}
                    </button>
                  )}
                </dt>
                <dd>{item.text}</dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
      <h2 className="admin-help-heading">Report a problem</h2>
      <ol className="admin-help-steps" data-testid="admin-help-report">
        <li>
          Open{' '}
          <button type="button" className="link-button" onClick={() => onSection('about')}>
            About
          </button>{' '}
          and press Copy details.
        </li>
        <li>Paste the details into your message to the person who looks after ServiceLedger.</li>
        <li>Say what you did, what you expected and what happened. Leave out names and contact details from reports.</li>
      </ol>
    </section>
  );
}
