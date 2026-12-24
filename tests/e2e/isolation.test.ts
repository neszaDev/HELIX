import { describe, expect, it } from "vitest";

import { type Docker, e2eTarget } from "./isolation";

type Box = { id: string; project: string; service: string; web?: string };

// A fake `docker` that answers the two calls the guard makes, from a list of running containers.
function fakeDocker(boxes: Box[]): Docker {
  return (args) => {
    if (args[0] === "ps") {
      const want = args.filter((a) => a.startsWith("label=")).map((a) => a.slice("label=".length));
      return boxes
        .filter((b) =>
          want.every(
            (w) => w === `com.docker.compose.project=${b.project}` || w === `com.docker.compose.service=${b.service}`,
          ),
        )
        .map((b) => b.id)
        .join("\n");
    }
    if (args[0] === "port") {
      const box = boxes.find((b) => b.id === args[1]);
      return box?.web ? `127.0.0.1:${box.web}` : "";
    }
    throw new Error(`unexpected docker call: ${args.join(" ")}`);
  };
}

// The developer's default stack is up on :3000 next to the isolated e2e stack on :13000.
const DEV: Box[] = [
  { id: "devdb", project: "helix", service: "db" },
  { id: "devweb", project: "helix", service: "web", web: "3000" },
];
const E2E: Box[] = [
  { id: "e2edb", project: "helix-e2e", service: "db" },
  { id: "e2eweb", project: "helix-e2e", service: "web", web: "13000" },
];
const both = fakeDocker([...DEV, ...E2E]);
const ok = { E2E_COMPOSE_PROJECT: "helix-e2e", WEB_URL: "http://localhost:13000" };

describe("e2eTarget", () => {
  it("picks the e2e stack's database while the developer stack is running", () => {
    expect(e2eTarget(ok, both)).toEqual({ project: "helix-e2e", db: "e2edb", webUrl: "http://localhost:13000" });
  });

  it("refuses when no e2e project is named", () => {
    expect(() => e2eTarget({ WEB_URL: ok.WEB_URL }, both)).toThrow(/E2E_COMPOSE_PROJECT/);
  });

  it("refuses the developer's default project", () => {
    expect(() => e2eTarget({ ...ok, E2E_COMPOSE_PROJECT: "helix" }, both)).toThrow(/helix-e2e/);
  });

  it("refuses a project that is not an e2e project", () => {
    expect(() => e2eTarget({ ...ok, E2E_COMPOSE_PROJECT: "helix-dev" }, both)).toThrow(/helix-e2e/);
  });

  it("refuses when WEB_URL is not set, instead of defaulting to :3000", () => {
    expect(() => e2eTarget({ E2E_COMPOSE_PROJECT: "helix-e2e" }, both)).toThrow(/WEB_URL/);
  });

  it("refuses a WEB_URL that the e2e stack does not serve (the developer's :3000)", () => {
    expect(() => e2eTarget({ ...ok, WEB_URL: "http://localhost:3000" }, both)).toThrow(/13000/);
  });

  it("refuses a non-local WEB_URL", () => {
    expect(() => e2eTarget({ ...ok, WEB_URL: "https://helix.example.com:13000" }, both)).toThrow(/local/);
  });

  it("refuses when the e2e stack is not running, even if the developer stack is", () => {
    expect(() => e2eTarget(ok, fakeDocker(DEV))).toThrow(/not running/);
  });

  it("refuses when the project has more than one database container", () => {
    const extra = { id: "e2edb2", project: "helix-e2e", service: "db" };
    expect(() => e2eTarget(ok, fakeDocker([...DEV, ...E2E, extra]))).toThrow(/2 db containers/);
  });
});

// The devagent e2e gate (finding N8a): API, web and browser in one container on an internal
// network whose only other member is a throwaway Postgres. There is no docker there.
describe("e2eTarget in the devagent sandbox", () => {
  const sb = {
    E2E_TARGET: "sandbox",
    DEVAGENT_SANDBOX: "1",
    WEB_URL: "http://localhost:3000",
    E2E_DATABASE_URL: "postgresql://helix:helix@devagent-pg-ab12:5432/helix",
  };
  const noDocker: Docker = () => {
    throw new Error("the sandbox has no docker");
  };

  it("queries the sandbox database inside the gate container", () => {
    expect(e2eTarget(sb, noDocker, true)).toEqual({
      project: "devagent-sandbox",
      db: sb.E2E_DATABASE_URL,
      webUrl: sb.WEB_URL,
      sandbox: true,
    });
  });

  it("refuses sandbox mode outside a container (on the developer's machine)", () => {
    expect(() => e2eTarget(sb, noDocker, false)).toThrow(/only inside the devagent sandbox/);
  });

  it("refuses sandbox mode without the sandbox image's marker", () => {
    expect(() => e2eTarget({ ...sb, DEVAGENT_SANDBOX: undefined }, noDocker, true)).toThrow(
      /only inside the devagent sandbox/,
    );
  });

  it("refuses when E2E_DATABASE_URL is not set", () => {
    expect(() => e2eTarget({ ...sb, E2E_DATABASE_URL: undefined }, noDocker, true)).toThrow(/E2E_DATABASE_URL/);
  });

  it.each(["localhost:5432", "127.0.0.1:5432", "[::1]:5432", "host.docker.internal:5432", "host.docker.internal:15432"])(
    "refuses a database on the host (%s)",
    (host) => {
      expect(() => e2eTarget({ ...sb, E2E_DATABASE_URL: `postgresql://helix:helix@${host}/helix` }, noDocker, true)).toThrow(
        /the sandbox's own Postgres/,
      );
    },
  );

  it("refuses a web address outside the container", () => {
    expect(() => e2eTarget({ ...sb, WEB_URL: "http://host.docker.internal:3000" }, noDocker, true)).toThrow(
      /local address/,
    );
  });
});
