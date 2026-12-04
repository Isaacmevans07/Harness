/**
 * 02 - An MCP server in TypeScript with the official v2 SDK. (Chapters 06 and 15)
 *
 * "property-tools": deterministic maths the property-finder agent should NOT do in its head.
 * LLMs are bad at arithmetic and amortisation formulas; tools are perfect. Same rule
 * applies everywhere: if code can compute it exactly, give the model a tool.
 *
 * Run / inspect:
 *   npm run mcp-server                                   (speaks MCP on stdin/stdout)
 *   npx @modelcontextprotocol/inspector npx tsx src/02-mcp-server.ts
 * Add to Claude Code (from the typescript/ folder):
 *   claude mcp add property-tools -- npx tsx src/02-mcp-server.ts
 *
 * This is general maths, not financial advice: lenders, fees and rates vary.
 */
import { McpServer } from "@modelcontextprotocol/server";
import { serveStdio } from "@modelcontextprotocol/server/stdio";
import * as z from "zod";

const PERIODS = { monthly: 12, fortnightly: 26, weekly: 52 } as const;

/** Standard amortising loan repayment: P * r / (1 - (1 + r)^-n). */
export function repayment(principal: number, annualRatePct: number, years: number, perYear: number): number {
  const n = years * perYear;
  const r = annualRatePct / 100 / perYear;
  if (r === 0) return principal / n; // edge case: 0% would divide by zero below
  return (principal * r) / (1 - Math.pow(1 + r, -n));
}

/**
 * A FACTORY that builds the server. serveStdio() calls it and decides the protocol era from the
 * client's first message: modern (2026-07-28, per-request _meta) or legacy (2025 `initialize`).
 * The older hand-wired style - `await server.connect(new StdioServerTransport())` - only speaks
 * the legacy era, which is why v2 recommends serveStdio.
 */
function buildServer(): McpServer {
  const server = new McpServer({ name: "property-tools", version: "0.1.0" });

  server.registerTool(
    "mortgage_repayment",
    {
      title: "Mortgage repayment",
      description:
        "Calculate the regular repayment, total interest and total paid for a principal-and-interest home loan. " +
        "Optionally also at a higher 'stress test' rate (lenders assess borrowers at a buffer above the actual rate).",
      inputSchema: z.object({
        principal: z.number().positive().describe("Loan amount in dollars (price minus deposit)"),
        annualRatePct: z.number().min(0).max(25).describe("Interest rate, % per year, e.g. 6.2"),
        years: z.number().int().min(1).max(40).default(30),
        frequency: z.enum(["monthly", "fortnightly", "weekly"]).default("monthly"),
        stressBufferPct: z.number().min(0).max(10).default(3).describe("Extra percentage points for a stress test"),
      }),
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ principal, annualRatePct, years, frequency, stressBufferPct }) => {
      const perYear = PERIODS[frequency];
      const pay = repayment(principal, annualRatePct, years, perYear);
      const stressed = repayment(principal, annualRatePct + stressBufferPct, years, perYear);
      const total = pay * years * perYear;
      const result = {
        frequency,
        repayment: Math.round(pay * 100) / 100,
        totalPaid: Math.round(total),
        totalInterest: Math.round(total - principal),
        stressRatePct: annualRatePct + stressBufferPct,
        stressedRepayment: Math.round(stressed * 100) / 100,
      };
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    },
  );

  server.registerTool(
    "distance_km",
    {
      title: "Straight-line distance",
      description:
        "Great-circle (as the crow flies) distance between two coordinates in km. Real travel time is longer; " +
        "use a routing service for commute times.",
      inputSchema: z.object({
        lat1: z.number().min(-90).max(90),
        lon1: z.number().min(-180).max(180),
        lat2: z.number().min(-90).max(90),
        lon2: z.number().min(-180).max(180),
      }),
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ lat1, lon1, lat2, lon2 }) => {
      const rad = (d: number) => (d * Math.PI) / 180;
      const a =
        Math.sin(rad(lat2 - lat1) / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
      const km = 6371 * 2 * Math.asin(Math.sqrt(a));
      return { content: [{ type: "text", text: `${km.toFixed(2)} km` }] };
    },
  );

  server.registerTool(
    "months_to_deposit",
    {
      title: "Months to reach a savings goal",
      description: "How many months until savings reach a target, given a monthly contribution (ignores interest).",
      inputSchema: z.object({
        target: z.number().positive(),
        saved: z.number().min(0),
        monthlySaving: z.number().positive(),
      }),
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async ({ target, saved, monthlySaving }) => {
      const months = Math.max(0, Math.ceil((target - saved) / monthlySaving));
      return { content: [{ type: "text", text: `${months} months` }] };
    },
  );

  return server;
}

// IMPORTANT for stdio servers: never console.log() - stdout carries the protocol. Log to stderr.
console.error("property-tools MCP server running on stdio");
serveStdio(buildServer);
