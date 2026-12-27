import { test, describe } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { LlmUnavailableError, OpenAiCompatibleBahLlm, outputSettings, wrapUserMessage } from "../src/bah.js";

/** Runs one call against a local stand-in for the model provider and returns what was sent. */
async function callWith(model: string, answer: { status: number; body: unknown }) {
  let sent: Record<string, unknown> = {};
  const server = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      sent = JSON.parse(raw);
      res.writeHead(answer.status, { "content-type": "application/json" }).end(JSON.stringify(answer.body));
    });
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    const llm = new OpenAiCompatibleBahLlm(url, "test-key", model, 400);
    const result = await llm.complete({ system: "sys", messages: [{ role: "user", content: "oi" }] }).catch((e: unknown) => e);
    return { sent, result };
  } finally {
    server.close();
  }
}

describe("Bah's model call", () => {
  test("a model that thinks first gets room for it on top of the reply", () => {
    for (const m of ["openai/gpt-6-luna", "gpt-6-luna", "openai/gpt-7"]) {
      assert.deepEqual(outputSettings(m, 400), { max_tokens: 2400, reasoning_effort: "low" }, m);
    }
  });

  test("other models keep the plain limit and get no unknown field", () => {
    for (const m of ["openai/gpt-4o-mini", "anthropic/claude-haiku-5.5", "google/gemini-2.5-flash", "openai/gpt-60b"]) {
      assert.deepEqual(outputSettings(m, 400), { max_tokens: 400 }, m);
    }
  });

  test("sends the settings and reads the reply and its token usage", async () => {
    const { sent, result } = await callWith("openai/gpt-6-luna", {
      status: 200,
      body: {
        model: "openai/gpt-6-luna",
        choices: [{ message: { content: "**Bah!** Aperta a tecla `G`.", reasoning: "hidden" } }],
        usage: { prompt_tokens: 1000, completion_tokens: 90, prompt_tokens_details: { cached_tokens: 800 } },
      },
    });
    assert.equal(sent.model, "openai/gpt-6-luna");
    assert.equal(sent.max_tokens, 2400);
    assert.equal(sent.reasoning_effort, "low");
    assert.deepEqual(result, {
      text: "Bah! Aperta a tecla G.",
      usage: { model: "openai/gpt-6-luna", inputTokens: 200, outputTokens: 90, cacheReadTokens: 800, cacheWriteTokens: 0 },
    });
  });

  test("a refused call (no credit, retired model) is reported as unavailable", async () => {
    const { result } = await callWith("openai/gpt-6-luna", { status: 402, body: { error: { message: "no credit" } } });
    assert.ok(result instanceof LlmUnavailableError);
    assert.match(result.message, /HTTP 402/);
  });

  test("the language rule stands next to the message, after the game state", () => {
    const text = wrapUserMessage("How do I fly a drone?", { map: "centro" }, "pt-BR");
    assert.match(text, /^<game_state>.*"lang":"pt-BR".*<\/game_state>\n<player_message>How do I fly a drone\?<\/player_message>\n\(Reply in the language/);
    assert.match(wrapUserMessage("ok", undefined, undefined), /^<player_message>ok<\/player_message>\n/);
  });
});
