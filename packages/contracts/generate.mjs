// Writes each API's contract and its TypeScript types from the backend code.
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";

const backend = new URL("../../services/backend/", import.meta.url);
for (const name of ["company", "platform"]) {
  const json = execFileSync("uv", ["run", "python", "-m", "imboni.openapi", name], { cwd: backend, maxBuffer: 64 * 1024 * 1024 });
  writeFileSync(new URL(`${name}.json`, import.meta.url), json);
  execFileSync("openapi-typescript", [`${name}.json`, "-o", `${name}.ts`], {
    cwd: new URL(".", import.meta.url),
    stdio: "inherit",
  });
}
