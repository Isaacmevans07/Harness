/**
 * 03 - See a page the way an agent does: Playwright accessibility snapshots. (Chapter 05)
 *
 *   npx playwright install chromium        (once)
 *   npm run snapshot -- https://www.adelaidemetro.com.au
 *   PROFILE_DIR=~/.agent-course/chrome-profile npm run snapshot -- https://example.com   (persistent login)
 *   HEADLESS=1 npm run snapshot -- https://example.com
 *
 * Prints the ARIA snapshot (roles + accessible names) that browser agents read instead of raw HTML,
 * shows role-based locators, and saves a screenshot. Read-only: it clicks nothing.
 */
import { chromium, type Browser, type BrowserContext } from "playwright";
import { homedir } from "node:os";

const url = process.argv[2] ?? "https://playwright.dev";
const headless = process.env.HEADLESS === "1";
const profileDir = process.env.PROFILE_DIR?.replace(/^~/, homedir());

// BROWSER_CHANNEL=chrome uses your installed Google Chrome instead of Playwright's Chromium download.
const channel = process.env.BROWSER_CHANNEL;
let browser: Browser | undefined;
let context: BrowserContext;
if (profileDir) {
  // Persistent profile: log in by hand once in the window; cookies are reused next time.
  // The agent never needs (or sees) your password.
  context = await chromium.launchPersistentContext(profileDir, { headless, channel });
} else {
  browser = await chromium.launch({ headless, channel });
  context = await browser.newContext();
}

try {
  const page = context.pages()[0] ?? (await context.newPage());
  await page.goto(url, { waitUntil: "domcontentloaded" });
  console.log(`# ${await page.title()}  (${page.url()})\n`);

  const snapshot = await page.locator("body").ariaSnapshot();
  console.log(snapshot.length > 6000 ? snapshot.slice(0, 6000) + "\n[...truncated]" : snapshot);

  // Role-based locators: how an agent (or a robust test) targets elements.
  const links = await page.getByRole("link").count();
  const buttons = await page.getByRole("button").count();
  const headings = await page.getByRole("heading").allInnerTexts();
  console.log(`\n${links} links, ${buttons} buttons. Headings: ${headings.slice(0, 5).join(" | ")}`);

  await page.screenshot({ path: "snapshot.png", fullPage: true });
  console.log("Saved snapshot.png");
} finally {
  await context.close();
  await browser?.close(); // forgetting this leaves the browser process running and your script never exits
}
