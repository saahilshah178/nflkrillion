/**
 * Test helper: runs a throwaway redis-server and a tiny HTTP server that speaks
 * the Upstash REST protocol (POST / with a command array, POST /pipeline with
 * an array of commands), so RedisStore can be tested through the real
 * @upstash/redis client and real Lua.
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { createServer, type Server } from "node:http";
import { connect, type Socket } from "node:net";
import type { AddressInfo } from "node:net";

type Reply = string | number | null | Reply[] | { error: string };

export function redisServerAvailable(): boolean {
  return spawnSync("redis-server", ["--version"]).status === 0;
}

class RespClient {
  private buffer = Buffer.alloc(0);
  private queue: { resolve: (r: Reply) => void }[] = [];

  constructor(private readonly socket: Socket) {
    socket.on("data", (chunk) => {
      this.buffer = Buffer.concat([this.buffer, chunk]);
      for (;;) {
        const parsed = this.parse(0);
        if (!parsed) break;
        this.buffer = this.buffer.subarray(parsed.end);
        this.queue.shift()?.resolve(parsed.value);
      }
    });
  }

  send(args: unknown[]): Promise<Reply> {
    const parts = args.map((a) => Buffer.from(typeof a === "string" ? a : JSON.stringify(a)));
    const head = `*${parts.length}\r\n`;
    const body = parts.map((p) => Buffer.concat([Buffer.from(`$${p.length}\r\n`), p, Buffer.from("\r\n")]));
    return new Promise((resolve) => {
      this.queue.push({ resolve });
      this.socket.write(Buffer.concat([Buffer.from(head), ...body]));
    });
  }

  private parse(at: number): { value: Reply; end: number } | null {
    const lineEnd = this.buffer.indexOf("\r\n", at);
    if (lineEnd < 0) return null;
    const type = String.fromCharCode(this.buffer[at]);
    const line = this.buffer.toString("utf8", at + 1, lineEnd);
    const next = lineEnd + 2;
    switch (type) {
      case "+":
        return { value: line, end: next };
      case "-":
        return { value: { error: line }, end: next };
      case ":":
        return { value: Number(line), end: next };
      case "$": {
        const len = Number(line);
        if (len < 0) return { value: null, end: next };
        if (this.buffer.length < next + len + 2) return null;
        return { value: this.buffer.toString("utf8", next, next + len), end: next + len + 2 };
      }
      case "*": {
        const n = Number(line);
        if (n < 0) return { value: null, end: next };
        const items: Reply[] = [];
        let pos = next;
        for (let i = 0; i < n; i++) {
          const item = this.parse(pos);
          if (!item) return null;
          items.push(item.value);
          pos = item.end;
        }
        return { value: items, end: pos };
      }
      default:
        throw new Error(`unexpected RESP type ${type}`);
    }
  }
}

function isError(r: Reply): r is { error: string } {
  return !!r && typeof r === "object" && !Array.isArray(r);
}

export interface RedisShim {
  url: string;
  token: string;
  /** Run a raw command against the backing redis-server. */
  command(...args: string[]): Promise<Reply>;
  /** Make the HTTP endpoint fail (simulate Upstash being unreachable). */
  setBroken(broken: boolean): void;
  stop(): Promise<void>;
}

export async function startRedisShim(): Promise<RedisShim> {
  const port = 20000 + Math.floor(Math.random() * 20000);
  const proc: ChildProcess = spawn("redis-server", ["--port", String(port), "--save", "", "--appendonly", "no"], {
    stdio: "ignore",
  });
  let socket: Socket | null = null;
  for (let i = 0; i < 50 && !socket; i++) {
    socket = await new Promise<Socket | null>((resolve) => {
      const s = connect(port, "127.0.0.1");
      s.once("connect", () => resolve(s));
      s.once("error", () => resolve(null));
    });
    if (!socket) await new Promise((r) => setTimeout(r, 50));
  }
  if (!socket) throw new Error("redis-server did not start");
  const client = new RespClient(socket);
  let broken = false;

  const server: Server = createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (c: Buffer) => chunks.push(c));
    req.on("end", async () => {
      if (broken) {
        res.writeHead(503, { "content-type": "application/json" }).end(JSON.stringify({ error: "unavailable" }));
        return;
      }
      const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      if (req.url?.startsWith("/pipeline")) {
        const out = [];
        for (const cmd of body as unknown[][]) {
          const r = await client.send(cmd);
          out.push(isError(r) ? { error: r.error } : { result: r });
        }
        res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(out));
        return;
      }
      const r = await client.send(body as unknown[]);
      if (isError(r)) res.writeHead(400, { "content-type": "application/json" }).end(JSON.stringify({ error: r.error }));
      else res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ result: r }));
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port: httpPort } = server.address() as AddressInfo;

  return {
    url: `http://127.0.0.1:${httpPort}`,
    token: "test-token",
    command: (...args) => client.send(args),
    setBroken: (b) => {
      broken = b;
    },
    stop: async () => {
      await new Promise<void>((resolve) => server.close(() => resolve()));
      socket.destroy();
      proc.kill();
    },
  };
}
