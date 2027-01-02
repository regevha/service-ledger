import { useState } from 'react';
import { getEmailIntakeStatus, listHeldFiles, type EmailIntakeStatus } from '../api/emailIntake';
import { attentionFirst, emailCardStatus, type CardStatus } from './adminCardStatus';
import { apiFetch } from '../api/http';
import { formatDateTime } from '../dates';
import { useAsyncEffect } from '../hooks/useAsyncEffect';
import { adminGroups, type AdminSection, type AdminTool } from './adminSections';
import { modelProviderNeedsChoice, PROVIDER_NAME, useModelProviderStatus } from './ModelProviderSettings';

/**
 * Admin's first page (owner, January 2, 2027: "Build it"): one section per group, in the menu's order, a card per
 * tool with what it is for and, where Admin already knows it, how it stands. A card that needs attention has a
 * coloured edge and comes first in its section. About is a footer line, not a card. Each card opens its tool at
 * its own address (#/admin/<tool>).
 */
export function AdminHome({ onSection, instrumentCount, providerEnabled }: {
  onSection: (s: AdminSection) => void;
  instrumentCount: number;
  providerEnabled: boolean;
}) {
  const [email, setEmail] = useState<EmailIntakeStatus | null>(null);
  const [held, setHeld] = useState<number | null>(null);
  useAsyncEffect(async (isCancelled) => {
    const status = await getEmailIntakeStatus().catch(() => null);
    if (isCancelled()) return;
    setEmail(status);
    if (!status?.enabled) return;
    const files = await listHeldFiles().catch(() => null);
    if (!isCancelled() && files) setHeld(files.length);
  }, [], '');
  const [translationShown, setTranslationShown] = useState<boolean | null>(null);
  useAsyncEffect(async (isCancelled) => {
    const setting = await apiFetch<{ show_translation_review: boolean }>('/admin/translation-review').catch(() => null);
    if (!isCancelled() && setting) setTranslationShown(setting.show_translation_review);
  }, [], '');
  const provider = useModelProviderStatus();

  function statusOf(id: AdminSection): CardStatus[] {
    if (id === 'email') return emailCardStatus(email, held);
    if (id === 'translation-review' && translationShown !== null) {
      return [{ text: translationShown ? 'Translation checked before reading' : 'Translation not checked before reading', attention: false }];
    }
    if (id === 'instruments') return [{ text: `${instrumentCount} ${instrumentCount === 1 ? 'instrument' : 'instruments'}`, attention: false }];
    if (id === 'model-provider' && provider?.enabled) {
      if (modelProviderNeedsChoice(provider)) return [{ text: 'Choose a provider', attention: true }];
      if (provider.selected) return [{ text: `Using ${PROVIDER_NAME[provider.selected]}`, attention: false }];
    }
    return [];
  }

  // The dev server has no build date ("development"): the footer then gives the version alone.
  const built = formatDateTime(__BUILD_DATE__);
  const builtText = built === __BUILD_DATE__ ? '' : ` · built ${built}`;
  return (
    <div className="admin-home" data-testid="admin-home">
      <h1 className="admin-title">Admin</h1>
      {adminGroups(providerEnabled).map((group) => {
        const cards = attentionFirst(group.items.filter((tool) => tool.id !== 'about').map((tool) => {
          const status = statusOf(tool.id);
          return { tool, status, attention: status.some((s) => s.attention) };
        }));
        return (
          <section key={group.id} className="admin-home-group" role="group" aria-labelledby={`admin-group-${group.id}`} data-testid={`admin-group-${group.id}`}>
            <h2 className="admin-home-heading" id={`admin-group-${group.id}`}>{group.label}</h2>
            <div className="admin-card-grid">
              {cards.map(({ tool, status, attention }) => <ToolCard key={tool.id} tool={tool} status={status} attention={attention} onOpen={() => onSection(tool.id)} />)}
            </div>
          </section>
        );
      })}
      <p className="admin-home-footer" data-testid="admin-home-footer">
        ServiceLedger {__APP_VERSION__}{builtText} ·{' '}
        <button type="button" className="link-button" data-testid="admin-nav-about" onClick={() => onSection('about')}>About</button>
      </p>
    </div>
  );
}

function ToolCard({ tool, status, attention, onOpen }: { tool: AdminTool; status: CardStatus[]; attention: boolean; onOpen: () => void }) {
  return (
    // The name is the button's name; what it is for and how it stands are its description, for screen readers.
    <button type="button" className="admin-tool-card" data-testid={`admin-nav-${tool.id}`} data-attention={attention || undefined} onClick={onOpen}
      aria-labelledby={`admin-card-${tool.id}`} aria-describedby={`admin-card-${tool.id}-text${status.length ? ` admin-card-${tool.id}-status` : ''}`}>
      <span className="admin-tool-name" id={`admin-card-${tool.id}`}>{tool.label}</span>
      <span className="admin-tool-text" id={`admin-card-${tool.id}-text`}>{tool.text}</span>
      {status.length > 0 && (
        <span className="admin-tool-status" id={`admin-card-${tool.id}-status`} data-testid={`admin-status-${tool.id}`}>
          {status.map((s) => <span key={s.text} className="status-pill" data-tone={s.attention ? 'warning' : 'neutral'}>{s.text}</span>)}
        </span>
      )}
    </button>
  );
}
