import { adminGroups } from './adminSections';

/**
 * Admin > Help: one short page (owner, #675). What each Admin section is for, a sentence each, and how to report
 * a problem. No links to outside sites; each section name opens that section.
 */
export function AdminHelp({ onSection, providerEnabled = false }: { onSection: (s: string) => void; providerEnabled?: boolean }) {
  return (
    <section className="admin-card admin-help" data-testid="admin-help">
      <h1 className="admin-title">Help</h1>
      <p className="admin-lead">What each part of Admin is for.</p>
      {adminGroups(providerEnabled).map((group) => (
        <div key={group.id} className="admin-help-group">
          <h2 className="admin-help-heading">{group.label}</h2>
          <dl className="admin-help-list">
            {group.items.map((item) => (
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
                <dd>{item.id === 'help' ? 'This page.' : item.text}</dd>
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
