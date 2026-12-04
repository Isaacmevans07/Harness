/**
 * 04 - Claude Agent SDK (TypeScript) on your Pro plan: custom tools + a subagent. (Chapter 07)
 *
 *   claude            # once: /login with your Pro account, /exit
 *   unset ANTHROPIC_API_KEY
 *   npm run agent-sdk
 *
 * Claude Code's loop does the work; we add an in-process MCP server with one tool and a cheaper
 * "checker" subagent. Personal use only (see chapter 07 for the terms).
 */
import { createSdkMcpServer, query, tool } from "@anthropic-ai/claude-agent-sdk";
import { z } from "zod";

if (process.env.ANTHROPIC_API_KEY) {
  console.warn("ANTHROPIC_API_KEY is set: this run will bill the API key, not your Pro plan.");
}

const repaymentTool = tool(
  "mortgage_repayment",
  "Monthly repayment for a principal-and-interest loan.",
  {
    principal: z.number().positive().describe("Loan amount in dollars"),
    annualRatePct: z.number().min(0).max(25).describe("Interest rate % per year"),
    years: z.number().int().min(1).max(40).describe("Loan term in years"),
  },
  async ({ principal, annualRatePct, years }) => {
    const r = annualRatePct / 100 / 12;
    const n = years * 12;
    const pay = r === 0 ? principal / n : (principal * r) / (1 - Math.pow(1 + r, -n));
    return { content: [{ type: "text", text: `$${pay.toFixed(2)} per month` }] };
  },
  { annotations: { readOnlyHint: true } },
);

const propertyServer = createSdkMcpServer({ name: "property", version: "1.0.0", tools: [repaymentTool] });

for await (const message of query({
  prompt:
    "Compare monthly repayments on a $520,000 loan over 30 years at 5.9% and at 8.9%. " +
    "Then ask the checker subagent to sanity-check the numbers.",
  options: {
    model: "sonnet",
    systemPrompt: "You are a careful property-finance calculator. Always use tools for arithmetic. Not financial advice.",
    mcpServers: { property: propertyServer },
    tools: [], // no built-in file/shell tools for this agent
    allowedTools: ["mcp__property__mortgage_repayment", "Agent"],
    agents: {
      checker: {
        description: "Re-computes loan numbers independently and flags discrepancies.",
        prompt: "Independently recompute the figures you are given using the tool and report any mismatch.",
        tools: ["mcp__property__mortgage_repayment"],
        model: "haiku",
      },
    },
    maxTurns: 12,
    settingSources: [], // ignore CLAUDE.md/settings in the current folder
  },
})) {
  if (message.type === "assistant") {
    for (const block of message.message.content) {
      if (block.type === "text" && block.text.trim()) console.log(block.text);
      if (block.type === "tool_use") console.log(`  -> ${block.name} ${JSON.stringify(block.input)}`);
    }
  } else if (message.type === "result") {
    console.log(`\n[${message.subtype}] est. $${message.total_cost_usd.toFixed(4)} (not billed on Pro)`);
  }
}
