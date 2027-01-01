"""Public confirmation page with a credential limited to one receipt preference."""
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.services.receipt_unsubscribe import UNSUBSCRIBE_PATH, confirm, unsubscribe_base

router = APIRouter(include_in_schema=False)

_STYLE = """
:root { color-scheme: light dark; font: 16px system-ui, sans-serif; background: #f4f6fa; color: #1b2230; }
body { margin: 0; min-height: 100dvh; display: grid; place-items: center; }
main { width: min(100% - 2rem, 26rem); box-sizing: border-box; padding: clamp(1.25rem, 6vw, 2rem);
  background: #fff; border: 1px solid #dde2ec; border-radius: 14px; line-height: 1.5; }
.product { margin: 0; color: #2c3b8f; font-weight: 600; }
h1 { margin: .5rem 0; font-size: 1.55rem; line-height: 1.2; }
button { min-height: 44px; max-width: 100%; padding: .5rem 1rem; border: 1px solid transparent;
  border-radius: 8px; background: #3b4fb8; color: #fff; font: 600 1rem system-ui, sans-serif; cursor: pointer; }
button:focus-visible { outline: 2px solid #3b4fb8; outline-offset: 3px; }
button:disabled { opacity: .65; cursor: default; }
#status:empty { margin: 0; }
@media (prefers-color-scheme: dark) {
  :root { background: #232a3b; color: #eef1f7; }
  main { background: #2c3448; border-color: #505a72; }
  .product { color: #aebcff; }
  button:focus-visible { outline-color: #aebcff; }
}
"""

_SCRIPT = """
const token = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
const button = document.querySelector('button');
const status = document.querySelector('#status');
const expired = 'This link is invalid or expired. Use the link in a recent receipt.';
if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
  status.textContent = expired;
} else {
  button.hidden = false;
  button.addEventListener('click', async () => {
    button.disabled = true;
    status.textContent = 'Saving your preference…';
    try {
      const response = await fetch(location.pathname, {
        method: 'POST', credentials: 'omit', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({token}),
      });
      if (response.ok) {
        document.querySelector('h1').textContent = 'Receipts turned off';
        document.querySelector('#intro').hidden = true;
        status.textContent = 'You can keep sending reports to ServiceLedger.';
        button.hidden = true;
        status.focus();
        return;
      }
      if (response.status === 404 || response.status === 422) {
        status.textContent = expired;
        button.hidden = true;
        status.focus();
        return;
      }
      throw new Error();
    } catch {
      status.textContent = 'Could not save your preference. Try again.';
      button.disabled = false;
    }
  });
}
"""

_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
}


class UnsubscribeConfirmation(BaseModel):
    token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


@router.get(UNSUBSCRIBE_PATH, response_class=HTMLResponse)
def unsubscribe_page():
    if unsubscribe_base(get_settings()) is None:
        raise HTTPException(404)
    nonce = token_urlsafe(18)
    policy = (f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
              "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Receipt emails · ServiceLedger</title><style nonce="{nonce}">{_STYLE}</style></head>
        <body><main><p class="product">ServiceLedger</p><h1>Turn off receipt emails?</h1>
        <p id="intro">You can still send reports to ServiceLedger.</p>
        <button type="button" hidden>Turn off receipts</button>
        <p id="status" role="status" tabindex="-1"></p>
        <noscript><p>Enable JavaScript to confirm your preference.</p></noscript></main>
        <script nonce="{nonce}">{_SCRIPT}</script></body></html>""",
        headers={**_HEADERS, "Content-Security-Policy": policy},
    )


@router.post(UNSUBSCRIBE_PATH, status_code=204)
def unsubscribe_confirmation(body: UnsubscribeConfirmation, db: Session = Depends(get_db)):
    if unsubscribe_base(get_settings()) is None or not confirm(db, body.token):
        raise HTTPException(404, headers=_HEADERS)
    return Response(status_code=204, headers=_HEADERS)
