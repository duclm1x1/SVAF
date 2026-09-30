import { spawn } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Resolves the bundled Python package directory and runs `svaf_cli.py`.
 *
 * The plugin shells out to Python rather than re-implementing the SVAF
 * pipeline in TypeScript: ffmpeg/ffprobe/yt-dlp/whisper/OCR are Python-native
 * dependencies that the agent already has, and keeping one implementation
 * avoids drift between the CLI, the MCP server, and the Dive tools.
 */

export interface SvafRunResult {
  readonly ok: boolean;
  readonly code: number | null;
  readonly stdout: string;
  readonly stderr: string;
  readonly json?: unknown;
}

/** The `python/` directory shipped next to `dist/`. */
export function pythonDir(): string {
  const here = dirname(fileURLToPath(import.meta.url));
  // dist/python-runner.js  ->  <plugin>/python
  return resolve(here, "..", "python");
}

/** Python interpreter: `SVAF_PYTHON` wins, else `python` on PATH. */
export function resolvePython(): string {
  return process.env.SVAF_PYTHON || process.env.SVAF_PYTHON_BIN || "python";
}

export function svafCliPath(): string {
  return resolve(pythonDir(), "svaf_cli.py");
}

export interface RunSvafOptions {
  readonly timeoutMs?: number;
  readonly env?: Record<string, string | undefined>;
}

/**
 * Run the SVAF CLI with the given argv and return captured output.
 * Never throws for a non-zero exit or a missing interpreter — the caller
 * receives a typed result so a tool failure stays explicit, not silent.
 */
export function runSvafCli(args: readonly string[], opts: RunSvafOptions = {}): Promise<SvafRunResult> {
  const timeoutMs = opts.timeoutMs ?? 15 * 60 * 1000;
  return new Promise<SvafRunResult>((resolvePromise) => {
    let child;
    try {
      child = spawn(resolvePython(), [svafCliPath(), ...args], {
        env: { ...process.env, ...(opts.env ?? {}) },
        windowsHide: true,
      });
    } catch (error) {
      resolvePromise({ ok: false, code: null, stdout: "", stderr: String(error) });
      return;
    }

    let stdout = "";
    let stderr = "";
    let settled = false;

    const timer = setTimeout(() => {
      if (!settled) {
        try {
          child.kill("SIGKILL");
        } catch {
          /* best effort */
        }
      }
    }, timeoutMs);

    const finish = (result: SvafRunResult): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolvePromise(result);
    };

    child.stdout?.on("data", (chunk: Buffer) => {
      stdout += chunk.toString();
    });
    child.stderr?.on("data", (chunk: Buffer) => {
      stderr += chunk.toString();
    });
    child.on("error", (error) => {
      finish({ ok: false, code: null, stdout, stderr: (stderr + "\n" + String(error)).trim() });
    });
    child.on("close", (code) => {
      let json: unknown;
      const trimmed = stdout.trim();
      if (trimmed) {
        try {
          json = JSON.parse(trimmed);
        } catch {
          json = undefined;
        }
      }
      finish({ ok: code === 0, code, stdout, stderr, json });
    });
  });
}
