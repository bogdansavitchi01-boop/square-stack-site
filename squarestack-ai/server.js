import express from "express";
import crypto from "node:crypto";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import JSZip from "jszip";
import { z } from "zod";

const app = express();
app.use(express.json({ limit: "12mb" }));

const PORT = Number(process.env.PORT || 3000);
const BASE_URL = process.env.PUBLIC_BASE_URL || "";
const downloads = new Map();
const MAX_SCRIPT = 512 * 1024;
const MAX_ASSET_BYTES = 8 * 1024 * 1024;
const MAX_TOTAL_BYTES = 20 * 1024 * 1024;

function safePath(path) {
  return typeof path === "string" &&
    path.length > 0 && path.length <= 180 &&
    !path.startsWith("/") && !path.includes("\\") &&
    !path.split("/").includes("..") &&
    /^[a-zA-Z0-9._/-]+$/.test(path);
}

function validateManifest(raw) {
  let manifest;
  try { manifest = JSON.parse(raw); }
  catch { throw new Error("mod.json nu conține JSON valid."); }

  if (!manifest || typeof manifest !== "object" || Array.isArray(manifest))
    throw new Error("Manifestul trebuie să fie un obiect JSON.");
  if (typeof manifest.id !== "string" || !/^[a-z0-9][a-z0-9._-]{0,63}$/.test(manifest.id))
    throw new Error("id invalid: folosește litere mici, cifre, punct, _ sau -.");
  if (typeof manifest.name !== "string" || !manifest.name.trim() || manifest.name.length > 100)
    throw new Error("name trebuie să fie un text de maximum 100 caractere.");
  const main = manifest.main || "mod.js";
  if (!safePath(main) || !main.endsWith(".js"))
    throw new Error("main trebuie să fie o cale .js sigură, de exemplu mod.js.");
  manifest.main = main;
  manifest.version = String(manifest.version || "1.0");
  return manifest;
}

function createMcpServer() {
  const server = new McpServer({ name: "squarestack-ai", version: "1.0.0" });

  server.tool(
    "validate_square_stack_mod",
    "Verifică manifestul mod.json și codul mod.js pentru formatul încărcătorului Square Stack. Nu execută codul modului.",
    {
      modJson: z.string().min(2).max(30000).describe("Conținutul complet al fișierului mod.json."),
      modJs: z.string().min(1).max(MAX_SCRIPT).describe("Conținutul complet al fișierului mod.js.")
    },
    async ({ modJson, modJs }) => {
      try {
        const manifest = validateManifest(modJson);
        if (!modJs.trim()) throw new Error("mod.js este gol.");
        return {
          content: [{ type: "text", text: "Validare reușită. " + manifest.name +
            " (" + manifest.id + "), versiunea " + manifest.version +
            ". Fișierul principal: " + manifest.main +
            ". Codul nu a fost executat." }]
        };
      } catch (error) {
        return { isError: true, content: [{ type: "text", text: error.message }] };
      }
    }
  );

  server.tool(
    "package_square_stack_mod",
    "Împachetează creația realizată de asistent într-un ZIP Square Stack. Include mod.json, mod.js și resurse opționale. Nu generează conținutul modului și nu execută JavaScript-ul.",
    {
      modJson: z.string().min(2).max(30000).describe("JSON complet pentru mod.json."),
      modJs: z.string().min(1).max(MAX_SCRIPT).describe("JavaScript complet pentru mod.js."),
      assets: z.array(z.object({
        path: z.string().describe("Cale relativă, de exemplu textures/item.svg."),
        base64: z.string().describe("Conținutul fișierului codificat Base64.")
      })).max(80).optional().describe("Resurse create de asistent, codificate Base64.")
    },
    async ({ modJson, modJs, assets = [] }) => {
      try {
        const manifest = validateManifest(modJson);
        if (!modJs.trim()) throw new Error("mod.js este gol.");
        const zip = new JSZip();
        zip.file("mod.json", JSON.stringify(manifest, null, 2));
        zip.file(manifest.main, modJs);

        let total = Buffer.byteLength(modJson) + Buffer.byteLength(modJs);
        const used = new Set(["mod.json", manifest.main]);
        for (const asset of assets) {
          if (!safePath(asset.path)) throw new Error("Cale de resursă invalidă: " + asset.path);
          if (used.has(asset.path)) throw new Error("Fișier duplicat: " + asset.path);
          if (typeof asset.base64 !== "string" || asset.base64.length > MAX_ASSET_BYTES * 1.4)
            throw new Error("Resursă prea mare: " + asset.path);
          const bytes = Buffer.from(asset.base64, "base64");
          if (!bytes.length || bytes.length > MAX_ASSET_BYTES)
            throw new Error("Dimensiune invalidă pentru: " + asset.path);
          total += bytes.length;
          if (total > MAX_TOTAL_BYTES) throw new Error("Pachetul depășește limita de 20 MB.");
          used.add(asset.path);
          zip.file(asset.path, bytes);
        }

        const buffer = await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE", compressionOptions: { level: 6 } });
        const id = crypto.randomBytes(18).toString("hex");
        downloads.set(id, { buffer, filename: manifest.id + ".zip", createdAt: Date.now() });
        const url = (BASE_URL || "").replace(/\/$/, "") + "/download/" + id;
        return {
          content: [{ type: "text", text: "ZIP creat pentru " + manifest.name +
            ". Fișiere: mod.json, " + manifest.main + " și " + assets.length +
            " resurse. Descarcă arhiva: " + (url || "/download/" + id) +
            ". Verifică modul într-o copie de test înainte de instalare." }],
          structuredContent: { downloadPath: "/download/" + id, filename: manifest.id + ".zip", files: ["mod.json", manifest.main, ...assets.map(a => a.path)] }
        };
      } catch (error) {
        return { isError: true, content: [{ type: "text", text: "Nu am putut crea ZIP-ul: " + error.message }] };
      }
    }
  );

  return server;
}

app.get("/", (_req, res) => res.type("html").send(`<!doctype html>
<html lang="ro"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SquareStack AI</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#101827;color:#edf3ff;font:16px system-ui;padding:32px}
main{max-width:760px;margin:auto;background:#1a2639;border:1px solid #34445d;border-radius:16px;padding:28px}
h1{margin-top:0;color:#8bd5ff}code{background:#0d1522;padding:3px 7px;border-radius:5px}
a{color:#8bd5ff}li{margin:9px 0}.tag{color:#8ce0ae}
</style><main><h1>🧱 SquareStack AI</h1>
<p>Server MCP pentru verificarea și împachetarea modurilor Square Stack.</p>
<ul><li><span class="tag">✓</span> Format: <code>mod.json</code> + <code>mod.js</code></li>
<li><span class="tag">✓</span> Resurse opționale în ZIP</li><li><span class="tag">✓</span> Validare fără executarea codului modului</li></ul>
<p>Endpoint MCP: <code>/mcp</code></p><p>Stare: <a href="/health">/health</a></p>
<p>Acest serviciu împachetează fișiere create de asistent; nu generează singur conținutul modului.</p></main></html>`));

app.get("/health", (_req, res) => res.json({ status: "ok", service: "squarestack-ai-mcp" }));

app.get("/download/:id", (req, res) => {
  const item = downloads.get(req.params.id);
  if (!item) return res.status(404).send("Arhiva nu mai este disponibilă. Generează din nou ZIP-ul.");
  res.setHeader("Content-Type", "application/zip");
  res.setHeader("Content-Disposition", 'attachment; filename="' + item.filename + '"');
  res.send(item.buffer);
});

app.post("/mcp", async (req, res) => {
  const server = createMcpServer();
  const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined });
  res.on("close", () => { transport.close(); server.close(); });
  try {
    await server.connect(transport);
    await transport.handleRequest(req, res, req.body);
  } catch (error) {
    if (!res.headersSent) res.status(500).json({ error: "MCP request failed" });
    console.error("MCP error:", error);
  }
});

app.listen(PORT, "0.0.0.0", () => console.log("SquareStack AI MCP pornit pe portul " + PORT));
