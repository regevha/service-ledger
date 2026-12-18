import { stepOf, type Phase } from './phases';

export function StepBar({ phase }: { phase: Phase }) {
  const stepIndex = stepOf(phase);
  // A card with its own title (no template yet) is not a failure, so the step is not marked failed.
  const failed = phase.name === 'error' && !phase.title ? phase.step : -1;
  const steps = ['Upload', 'Report type', 'Review & finalize'];
  return (
    <div className="steps" data-testid="intake-steps">
      {steps.map((label, i) => (
        <div
          key={label}
          data-testid="intake-step"
          className={`step ${i === stepIndex ? 'active' : ''} ${i < stepIndex ? 'done' : ''} ${i === failed ? 'failed' : ''}`}
        >
          <span className="num">{i < stepIndex ? '✓' : i + 1}</span> {label}
        </div>
      ))}
    </div>
  );
}
