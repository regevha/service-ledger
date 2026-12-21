import { type Page } from '@playwright/test';

// Checks shared by the iPhone and iPad specs (tagged @phone and @ipad). Most of them read the stylesheets
// the browser has loaded (document.styleSheets), so they test the CSS rules themselves, not the pixels:
// emulation gives 100vh the window's height, so a 100vh bug is only visible on a real device.

/** The page is no wider than the window: nothing scrolls sideways. */
export async function sidewaysOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

/** Every style rule that sets :hover and is not inside an @media (hover: hover) block. */
export async function hoverRulesOutsideGuard(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const walk = (rules: CSSRuleList, guarded: boolean) => {
      for (const rule of Array.from(rules)) {
        // Style rules come first: a style rule can carry nested rules too (CSS nesting), so `cssRules` alone does not tell them apart.
        if (rule instanceof CSSStyleRule) {
          if (!guarded && rule.selectorText.includes(':hover')) out.push(rule.selectorText.slice(0, 120));
        } else if (rule instanceof CSSMediaRule) {
          const guard = guarded || rule.conditionText.replace(/\s+/g, '').includes('hover:hover');
          walk(rule.cssRules, guard);
        } else if ('cssRules' in rule && rule.cssRules) {
          walk((rule as CSSGroupingRule).cssRules, guarded);
        }
      }
    };
    for (const sheet of Array.from(document.styleSheets)) {
      let rules: CSSRuleList;
      try {
        rules = sheet.cssRules;
      } catch {
        continue; // a cross-origin sheet cannot be read; the app ships none
      }
      walk(rules, false);
    }
    return out;
  });
}

/**
 * Every style rule that sets a height-like property to 100vh without a 100dvh or 100svh declaration after it
 * in the same rule. Returns the selectors of the offending rules.
 */
export async function vhRulesWithoutDynamicFallback(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const walk = (rules: CSSRuleList) => {
      for (const rule of Array.from(rules)) {
        if (rule instanceof CSSStyleRule) {
          const style = rule.style;
          let vhIndex = -1;
          let dynamicAfter = false;
          for (let i = 0; i < style.length; i++) {
            const value = style.getPropertyValue(style.item(i));
            if (/\b100vh\b/.test(value) && vhIndex < 0) vhIndex = i;
            else if (vhIndex >= 0 && /\b100(dvh|svh)\b/.test(value)) dynamicAfter = true;
          }
          if (vhIndex >= 0 && !dynamicAfter) out.push(rule.selectorText.slice(0, 120));
        } else if ('cssRules' in rule && rule.cssRules) {
          walk((rule as CSSGroupingRule).cssRules);
        }
      }
    };
    for (const sheet of Array.from(document.styleSheets)) {
      let rules: CSSRuleList;
      try {
        rules = sheet.cssRules;
      } catch {
        continue;
      }
      walk(rules);
    }
    return out;
  });
}

/** An element's height minus the window's height: positive means the element is taller than the window. */
export async function heightOverWindow(page: Page, selector: string): Promise<number> {
  return page.locator(selector).first().evaluate((el) => Math.round(el.getBoundingClientRect().height - window.innerHeight));
}

/** Width of the page shell (.wrap) in CSS pixels. */
export async function shellWidth(page: Page): Promise<number> {
  return page.locator('.wrap').first().evaluate((el) => Math.round(el.getBoundingClientRect().width));
}
