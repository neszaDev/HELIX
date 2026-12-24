# devagent verification sandbox (ARCHITECTURE §15). Built by `devagent sandbox build` from the
# base branch's dependency manifests only: no repository code is copied in. Gate runs mount the
# task worktree at /work, with no network, as a non-root user, on a read-only root.
FROM python:3.12-slim
COPY --from=node:22-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /usr/local/bin/uv
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && npm install -g --no-fund --no-audit pnpm@11.9.0 \
 && apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

# Web dependencies at /work/node_modules: the worktree bind mount hides /work, so gate runs get
# them back through a read-only volume seeded from this layer.
WORKDIR /work
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
# Tools write caches inside node_modules; gate runs mount a tmpfs on each of these.
RUN pnpm install --frozen-lockfile && rm -rf /root/.cache /root/.local/share/pnpm \
 && mkdir -p node_modules/.vite-temp node_modules/.vite node_modules/.cache

# Google Fonts for `next build` (finding N8a). The build fetches them, and gate runs have no
# network, so the responses are captured here (network allowed) with Next's own parser, URL
# builder and fetcher, then read back through Next's NEXT_FONT_GOOGLE_MOCKED_RESPONSES hook.
# Turbopack fetches each font file in that CSS over HTTP, so the CSS points at a loopback server
# that /opt/fonts/with-fonts runs inside the gate container only. Real Google CSS and font files,
# same request URLs. The fonts follow the base branch's layout.tsx (a build file, outside the
# tag). `capture.cjs --check src` is the web-build and e2e precheck: a font call in the worktree
# that the image did not capture makes those gates UNVERIFIED, never FAIL (review R-M4, R-M5).
COPY <<"EOF" /opt/fonts/capture.cjs
"use strict";
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const G = "next/dist/compiled/@next/font/dist/google";
const { validateGoogleFontFunctionCall } = require(`${G}/validate-google-font-function-call`);
const { getFontAxes } = require(`${G}/get-font-axes`);
const { getGoogleFontsUrl } = require(`${G}/get-google-fonts-url`);
const { fetchResource } = require(`${G}/fetch-resource`);
const swc = require("next/dist/build/swc");

const TARGET = "next/font/google/target.css?";
const SERVED = "http://127.0.0.1:47123/"; // /opt/fonts/with-fonts serves out/files here

async function fontCalls(file) {
  const { code } = await swc.transform(fs.readFileSync(file, "utf8"), {
    filename: path.basename(file),
    jsc: { parser: { syntax: "typescript", tsx: true }, target: "es2022" },
    fontLoaders: { fontLoaders: ["next/font/google"], relativeFilePathFromRoot: file },
  });
  const calls = [];
  for (const m of code.matchAll(/["']next\/font\/google\/target\.css\?(\{.*?\})["']/g)) {
    calls.push(JSON.parse(m[1]));
  }
  if (code.includes(TARGET) && calls.length === 0) throw new Error(`unparsed font call in ${file}`);
  return calls;
}

function fontUrl(call) {
  const f = validateGoogleFontFunctionCall(call.import, call.arguments[0]);
  return getGoogleFontsUrl(f.fontFamily, getFontAxes(f.fontFamily, f.weights, f.styles, f.selectedVariableAxes), f.display);
}

function* sources(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) yield* sources(p);
    else if (/\.[cm]?[jt]sx?$/.test(e.name) && fs.readFileSync(p, "utf8").includes("next/font/google")) yield p;
  }
}

// --check <dir>: every next/font/google call under dir must have a captured response
async function check(dir) {
  await swc.loadBindings();
  const mock = require("/opt/fonts/mock.cjs");
  const missing = [];
  for (const file of sources(dir)) {
    for (const call of await fontCalls(file)) if (!(fontUrl(call) in mock)) missing.push(`${file}: ${call.import}`);
  }
  if (missing.length) {
    console.error(`fonts not in the image (run devagent sandbox build): ${missing.join(", ")}`);
    process.exit(1);
  }
}

async function main() {
  if (process.argv[2] === "--check") return check(process.argv[3]);
  const sep = process.argv.indexOf("--");
  const files = process.argv.slice(2, sep);
  const out = process.argv[sep + 1];
  if (sep < 0 || !out || files.length === 0) throw new Error("usage: capture_fonts.cjs <files> -- <out dir>");
  await swc.loadBindings();
  fs.mkdirSync(path.join(out, "files"), { recursive: true });
  const mock = {};
  for (const file of files) {
    for (const call of await fontCalls(file)) {
      const url = fontUrl(call);
      if (url in mock) continue;
      let css = (await fetchResource(url, false, `fetch ${url}`)).toString("utf8");
      for (const [, remote] of [...css.matchAll(/url\((https:\/\/[^)]+)\)/g)]) {
        const data = await fetchResource(remote, false, `fetch ${remote}`);
        const name = crypto.createHash("sha256").update(data).digest("hex") + path.extname(new URL(remote).pathname);
        fs.writeFileSync(path.join(out, "files", name), data);
        css = css.split(remote).join(SERVED + name);
      }
      // every font must come from the loopback server: no remote URL may remain
      if (css.split("url(").length !== css.split("url(" + SERVED).length || !css.includes("@font-face")) {
        throw new Error(`bad CSS for ${url}`);
      }
      mock[url] = css;
      console.log(`captured ${call.import}: ${url}`);
    }
  }
  if (Object.keys(mock).length === 0) throw new Error("no next/font/google call found");
  fs.writeFileSync(path.join(out, "mock.cjs"), `module.exports = ${JSON.stringify(mock, null, 1)};\n`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
EOF
COPY src/app/layout.tsx /opt/fonts/in/layout.tsx
RUN NODE_PATH=/work/node_modules node /opt/fonts/capture.cjs /opt/fonts/in/layout.tsx -- /opt/fonts
COPY --chmod=755 <<"EOF" /opt/fonts/with-fonts
#!/bin/sh
# Runs "$@" with the captured fonts: serves them on the container's loopback, then stops.
python3 -m http.server 47123 --bind 127.0.0.1 --directory /opt/fonts/files >/dev/null 2>&1 &
srv=$!
python3 -c "import socket, time
for _ in range(100):
    try:
        socket.create_connection(('127.0.0.1', 47123), 1).close()
        break
    except OSError:
        time.sleep(0.1)
else:
    raise SystemExit('with-fonts: the font server did not start')" || { kill $srv; exit 1; }
NEXT_FONT_GOOGLE_MOCKED_RESPONSES=/opt/fonts/mock.cjs "$@"
rc=$?
kill $srv
exit $rc
EOF
ENV NEXT_TELEMETRY_DISABLED=1

# The e2e gate (scripts/e2e_sandbox.sh, N8a): Chromium for Playwright and psql for its sql helper.
# DEVAGENT_SANDBOX marks this image; tests/e2e/isolation.ts allows its sandbox target only here.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright DEVAGENT_SANDBOX=1
RUN pnpm exec playwright install --with-deps --only-shell chromium \
 && apt-get update && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/* /root/.cache

# API environment outside /work, with the dev group (pytest, ruff, mypy).
ENV UV_PROJECT_ENVIRONMENT=/opt/api-venv UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
COPY api/pyproject.toml api/uv.lock api/.python-version /opt/api/
RUN cd /opt/api && uv sync --frozen --no-install-project && rm -rf /root/.cache
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
RUN /opt/api-venv/bin/python -c "import sys; from fastembed import TextEmbedding; TextEmbedding(sys.argv[1], cache_dir='/opt/models')" "$EMBEDDING_MODEL" \
 && chmod -R a+rX /opt /work/node_modules

ENV UV_NO_SYNC=1 UV_FROZEN=1 UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never HF_HUB_OFFLINE=1 \
    MODELS_DIR=/opt/models PATH=/opt/api-venv/bin:$PATH
