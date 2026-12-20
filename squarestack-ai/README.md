# SquareStack AI

MCP server for ChatGPT that validates and packages assistant-authored Square Stack mods.

## Tools
- `validate_square_stack_mod`: validates `mod.json` and checks that `mod.js` is present.
- `package_square_stack_mod`: creates a ZIP with `mod.json`, `mod.js`, and optional base64 assets.

The assistant creates the mod's code and pixel-art resources. This server only validates and packages them; it does not generate or execute mod code.

## Square Stack manifest
```json
{
  "id": "example.mod",
  "name": "Example Mod",
  "version": "1.0",
  "main": "mod.js"
}
```

## Run
```sh
npm install
npm start
```

Set `PUBLIC_BASE_URL` to the public HTTPS service URL so ZIP download links are absolute.

## MCP endpoint
`POST /mcp` (Streamable HTTP).

## Safety
Mod JavaScript runs in the game page when enabled. Only install code you trust. This service never executes uploaded/generated mod code.
