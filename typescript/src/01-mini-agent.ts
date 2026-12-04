/**
 * 01 - The agent loop in TypeScript, using nothing but fetch(). (Chapter 04)
 *
 *   npm run mini-agent -- "What is in this folder?"
 *
 * Same idea as python/examples/03_mini_agent.py, OpenAI-compatible format, Ollama by default (free).
 * Env: BASE_URL (default http://localhost:11434/v1), MODEL (default qwen3.5:9b), API_KEY.
 */
import { readdir, readFile } from "node:fs/promises";
import { resolve, relative, sep } from "node:path";

const BASE_URL = process.env.BASE_URL ?? "http://localhost:11434/v1";
const MODEL = process.env.MODEL ?? "qwen3.5:9b";
const API_KEY = process.env.API_KEY ?? "";
const ROOT = resolve(process.cwd());

type ToolFn = (args: Record<string, unknown>) => Promise<string>;

// Keep every path inside ROOT: the smallest possible "jail".
function inside(p: string): string {
  const full = resolve(ROOT, p);
  if (full !== ROOT && !full.startsWith(ROOT + sep)) throw new Error(`${p} is outside the project`);
  return full;
}

const FUNCS: Record<string, ToolFn> = {
  async list_files({ path = "." }) {
    const entries = await readdir(inside(String(path)), { withFileTypes: true });
    return entries
      .filter((e) => !["node_modules", ".git"].includes(e.name))
      .map((e) => relative(ROOT, resolve(inside(String(path)), e.name)) + (e.isDirectory() ? "/" : ""))
      .join("\n");
  },
  async read_file({ path }) {
    return (await readFile(inside(String(path)), "utf8")).slice(0, 8000);
  },
};

const TOOLS = [
  {
    type: "function",
    function: {
      name: "list_files",
      description: "List files in a folder of the project (not recursive).",
      parameters: { type: "object", properties: { path: { type: "string" } } },
    },
  },
  {
    type: "function",
    function: {
      name: "read_file",
      description: "Read a UTF-8 text file from the project.",
      parameters: { type: "object", properties: { path: { type: "string" } }, required: ["path"] },
    },
  },
];

interface ToolCall {
  id: string;
  function: { name: string; arguments: string };
}
interface ChatMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string | null;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
}

async function chat(messages: ChatMessage[]): Promise<ChatMessage> {
  const res = await fetch(`${BASE_URL}/chat/completions`, {
    method: "POST",
    headers: { "content-type": "application/json", ...(API_KEY ? { authorization: `Bearer ${API_KEY}` } : {}) },
    body: JSON.stringify({ model: MODEL, messages, tools: TOOLS }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  const data = (await res.json()) as { choices: { message: ChatMessage }[] };
  return data.choices[0].message;
}

export async function run(task: string, maxTurns = 15): Promise<string> {
  const messages: ChatMessage[] = [
    { role: "system", content: "You are a helpful coding agent. Look at files with tools before answering." },
    { role: "user", content: task },
  ];
  for (let turn = 0; turn < maxTurns; turn++) {
    const msg = await chat(messages);
    messages.push(msg);
    if (!msg.tool_calls?.length) return msg.content ?? "";
    for (const call of msg.tool_calls) {
      let result: string;
      try {
        const args = JSON.parse(call.function.arguments || "{}") as Record<string, unknown>;
        const fn = FUNCS[call.function.name];
        result = fn ? await fn(args) : `Unknown tool ${call.function.name}`;
      } catch (err) {
        result = `ERROR: ${(err as Error).message}`; // errors are information for the model
      }
      console.error(`  -> ${call.function.name} ${call.function.arguments} -> ${result.slice(0, 80)}`);
      messages.push({ role: "tool", tool_call_id: call.id, content: result });
    }
  }
  return "Stopped: too many turns.";
}

if (import.meta.url === `file://${process.argv[1]}` || process.argv[1]?.endsWith("01-mini-agent.ts")) {
  const task = process.argv.slice(2).join(" ") || "List the files here and summarise this project.";
  console.log(await run(task));
}
