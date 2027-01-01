// Set at build time by `define` in vite.config.ts (Admin > About).
/** The app version: APP_VERSION when the build sets it, else the commit it was built from; "development" on the dev server. */
declare const __APP_VERSION__: string;
/** When the build ran, as an ISO date and time; "development" on the dev server. */
declare const __BUILD_DATE__: string;
