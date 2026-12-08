/** Model-facing tools for the offline workspace. Never execute model input on the host. */
import { spawn } from "node:child_process";
import { appendFileSync } from "node:fs";
import { posix } from "node:path";

export interface WorkspaceSandbox {
	container: string;
	policyLog: string;
	timeout: number;
}

const MAX_OUTPUT = 64 * 1024;

// All file I/O is inside Docker. Resolve symlinks in the container's view, where host paths are absent.
// O_NONBLOCK and regular-file validation keep reads from hanging on named pipes or device files.
const FILE_TOOL = `
from pathlib import Path
import os, stat, sys

action, name = sys.argv[1:]
root = Path("/workspace")
path = Path(name).resolve()
if path != root and root not in path.parents:
    sys.exit(42)
if action == "write":
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT
else:
    flags = os.O_RDONLY
fd = os.open(path, flags | os.O_NONBLOCK | os.O_NOFOLLOW, 0o644)
with os.fdopen(fd, "wb" if action == "write" else "rb") as file:
    if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        sys.exit("Expected a regular file.")
    if action == "write":
        file.truncate(0)
        file.write(sys.stdin.buffer.read(1024 * 1024 + 1))
    else:
        sys.stdout.buffer.write(file.read(65537))
`;

function execute(config: WorkspaceSandbox, args: string[], input: string, signal?: AbortSignal) {
	return new Promise<{ code: number | null; text: string }>((resolve, reject) => {
		const child = spawn("docker", ["exec", "-i", config.container, ...args], {
			stdio: ["pipe", "pipe", "pipe"], signal,
		});
		const chunks: Buffer[] = [];
		let bytes = 0;
		let truncated = false;
		const collect = (chunk: Buffer) => {
			const size = Math.min(chunk.length, MAX_OUTPUT - bytes);
			if (size) chunks.push(chunk.subarray(0, size));
			bytes += size;
			truncated ||= size < chunk.length;
		};
		child.stdout.on("data", collect);
		child.stderr.on("data", collect);
		child.on("error", reject);
		child.stdin.on("error", (err: NodeJS.ErrnoException) => {
			if (err.code !== "EPIPE") reject(err);
		});
		child.on("close", (code) => resolve({
			code, text: Buffer.concat(chunks).toString() + (truncated ? "\n[Output truncated]" : ""),
		}));
		child.stdin.end(input);
	});
}

export function registerWorkspaceTools(pi: any, config: WorkspaceSandbox): string[] {
	const deny = () => {
		appendFileSync(config.policyLog, "A file tool was denied access outside /workspace.\n");
		throw new Error("Workspace policy: this path is outside /workspace.");
	};
	const file = async (action: "read" | "write", name: string, input: string, signal?: AbortSignal) => {
		const path = posix.resolve("/workspace", name);
		if (path !== "/workspace" && !path.startsWith("/workspace/")) deny();
		if (Buffer.byteLength(input) > 1024 * 1024) throw new Error("File writes are limited to 1 MiB.");
		const result = await execute(config, ["timeout", "10", "python", "-I", "-c", FILE_TOOL, action, path], input, signal);
		if (result.code === 42) deny();
		if (result.code !== 0) throw new Error(result.text || "Workspace file tool failed.");
		return result.text;
	};
	const string = { type: "string" };
	const schema = (properties: Record<string, object>, required = Object.keys(properties)) => ({
		type: "object", properties, required, additionalProperties: false,
	});
	const text = (value: string) => ({ content: [{ type: "text", text: value || "(no output)" }] });
	pi.registerTool({
		name: "bash", label: "Workspace Bash",
		description: "Run a shell command in the offline /workspace container.",
		promptSnippet: "Run a shell command in /workspace, with no network access.",
		parameters: schema({ command: string, timeout: { type: "integer", minimum: 1 } }, ["command"]),
		async execute(_id: string, args: { command: string; timeout?: number }, signal: AbortSignal) {
			const seconds = Math.min(args.timeout ?? config.timeout, config.timeout);
			const result = await execute(config, ["timeout", "--kill-after=2", String(seconds), "bash", "-c", args.command], "", signal);
			return text(result.code === 0 ? result.text : `Exit status ${result.code}\n${result.text}`);
		},
	});
	pi.registerTool({
		name: "read", label: "Workspace read",
		description: "Read a text file under /workspace. Output is limited to 64 KiB.",
		promptSnippet: "Read a text file in /workspace.",
		parameters: schema({ path: string }),
		async execute(_id: string, args: { path: string }, signal: AbortSignal) {
			return text(await file("read", args.path, "", signal));
		},
	});
	pi.registerTool({
		name: "write", label: "Workspace write",
		description: "Create or replace a text file under /workspace.",
		promptSnippet: "Write a text file in /workspace.",
		parameters: schema({ path: string, content: string }),
		async execute(_id: string, args: { path: string; content: string }, signal: AbortSignal) {
			await file("write", args.path, args.content, signal);
			return text(`Wrote ${args.path}.`);
		},
	});
	return ["bash", "read", "write"];
}
