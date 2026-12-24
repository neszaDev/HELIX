// Fail-closed target for the e2e suite: the browser and every SQL query must reach the same
// isolated Compose project (`helix-e2e*`, see docker/compose.e2e.yml), never the developer's
// default `helix` stack. Containers are found by their Compose labels with plain `docker`, so no
// Compose file (and no env file it names) is loaded to run a query.

import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";

export type Docker = (args: string[]) => string;

// Synchronous, so it blocks Playwright's own timeouts: bound it.
export const docker: Docker = (args) => execFileSync("docker", args, { timeout: 20_000 }).toString().trim();

export interface Target {
  project: string;
  db: string; // a container id, or in the sandbox a Postgres URL for psql
  webUrl: string;
  sandbox?: true;
}

const HOW = "start it with docker/compose.e2e.yml (see the header of that file)";

function only(docker: Docker, project: string, service: string): string {
  const ids = docker([
    "ps",
    "-q",
    "--filter",
    `label=com.docker.compose.project=${project}`,
    "--filter",
    `label=com.docker.compose.service=${service}`,
  ])
    .split("\n")
    .filter(Boolean);
  if (ids.length === 0) throw new Error(`e2e stack ${project} is not running (no ${service} container); ${HOW}`);
  if (ids.length > 1) throw new Error(`e2e stack ${project} has ${ids.length} ${service} containers; expected 1`);
  return ids[0];
}

function localWeb(env: Record<string, string | undefined>): URL {
  const webUrl = env.WEB_URL;
  if (!webUrl) throw new Error(`WEB_URL is not set; ${HOW}`);
  const url = new URL(webUrl);
  if (!["localhost", "127.0.0.1"].includes(url.hostname)) {
    throw new Error(`WEB_URL must be a local address, not ${url.hostname}`);
  }
  return url;
}

// The devagent e2e gate (scripts/e2e_sandbox.sh): API, web and browser in one container whose
// network holds only a throwaway Postgres. The image sets DEVAGENT_SANDBOX; the developer's
// machine has neither it nor /.dockerenv.
function sandboxTarget(env: Record<string, string | undefined>, inContainer: boolean): Target {
  if (env.DEVAGENT_SANDBOX !== "1" || !inContainer) {
    throw new Error("E2E_TARGET=sandbox runs only inside the devagent sandbox");
  }
  const db = env.E2E_DATABASE_URL;
  if (!db) throw new Error("E2E_DATABASE_URL is not set");
  if (["localhost", "127.0.0.1", "[::1]", "host.docker.internal"].includes(new URL(db).hostname)) {
    throw new Error("E2E_DATABASE_URL must name the sandbox's own Postgres, not a host address");
  }
  localWeb(env);
  return { project: "devagent-sandbox", db, webUrl: env.WEB_URL as string, sandbox: true };
}

export function e2eTarget(
  env: Record<string, string | undefined>,
  docker: Docker,
  inContainer = existsSync("/.dockerenv"),
): Target {
  if (env.E2E_TARGET === "sandbox") return sandboxTarget(env, inContainer);
  const project = env.E2E_COMPOSE_PROJECT;
  if (!project) throw new Error(`E2E_COMPOSE_PROJECT is not set; ${HOW}`);
  if (!/^helix-e2e[a-z0-9_-]*$/.test(project)) {
    throw new Error(`E2E_COMPOSE_PROJECT must name an e2e project (helix-e2e...), not ${JSON.stringify(project)}`);
  }
  const webUrl = env.WEB_URL as string;
  const url = localWeb(env);
  const db = only(docker, project, "db");
  const published = docker(["port", only(docker, project, "web"), "3000/tcp"])
    .split("\n")
    .map((line) => line.trim().split(":").pop());
  if (!published.includes(url.port)) {
    throw new Error(`WEB_URL port ${url.port || "(none)"} is not served by ${project} (its web is on ${published.join(", ")})`);
  }
  return { project, db, webUrl };
}
