type Buffer = any
type BufferEncoding = string

declare const Buffer: {
  alloc(size: number): Buffer
  concat(chunks: Buffer[]): Buffer
  from(data: string, encoding?: string): Buffer
}

declare const process: {
  env: Record<string, string | undefined>
  pid: number
  versions: Record<string, string | undefined>
  getuid?: () => number
}

declare function setTimeout(fn: (...args: any[]) => void, ms?: number): any
declare function clearTimeout(timer: any): void

declare module "path" {
  export function join(...parts: string[]): string
  export function basename(path: string): string
  export function dirname(path: string): string
  export function relative(from: string, to: string): string
  export function isAbsolute(path: string): boolean
}

declare module "node:path" {
  export function join(...parts: string[]): string
  export function basename(path: string): string
  export function dirname(path: string): string
  export function relative(from: string, to: string): string
  export function isAbsolute(path: string): boolean
}

declare module "fs" {
  export function existsSync(path: string): boolean
  export function mkdirSync(path: string, options?: { recursive?: boolean; mode?: number }): void
  export function writeFileSync(path: string, data: string, encoding?: string): void
  export function readFileSync(path: string, encoding?: BufferEncoding): string
  export function readdirSync(path: string): string[]
  export function statSync(path: string): { mtimeMs: number; mode: number; uid: number; isSocket?: () => boolean }
  export function chmodSync(path: string, mode: number): void
  export function unlinkSync(path: string): void
  export function renameSync(oldPath: string, newPath: string): void
  export function appendFileSync(path: string, data: string): void
}

declare module "node:fs" {
  export function existsSync(path: string): boolean
  export function mkdirSync(path: string, options?: { recursive?: boolean; mode?: number }): void
  export function writeFileSync(path: string, data: string, encoding?: string): void
  export function readFileSync(path: string, encoding?: BufferEncoding): string
  export function readdirSync(path: string): string[]
  export function readdirSync(path: string, options: { withFileTypes: true }): Array<{ name: string; isFile(): boolean; isDirectory(): boolean }>
  export function rmdirSync(path: string): void
  export function statSync(path: string): { mtimeMs: number; mode: number; uid: number; isSocket?: () => boolean }
  export function chmodSync(path: string, mode: number): void
  export function unlinkSync(path: string): void
  export function renameSync(oldPath: string, newPath: string): void
  export function appendFileSync(path: string, data: string): void
}

declare module "node:child_process" {
  export function execFile(
    file: string,
    args: string[],
    options: { timeout?: number; maxBuffer?: number; env?: Record<string, string | undefined> },
    callback: (err: (Error & { killed?: boolean }) | null, stdout: string, stderr: string) => void,
  ): { stdin: { on(event: string, callback: () => void): void; end(data: string): void } }
  interface ChildProcess {
    on(event: string, callback: (err: Error) => void): ChildProcess
    unref(): void
  }
  export function spawn(
    file: string,
    args: string[],
    options: { detached?: boolean; stdio?: string; env?: Record<string, string | undefined> },
  ): ChildProcess
}

declare module "os" {
  export function homedir(): string
}

declare module "process" {
  export const platform: string
}

declare module "crypto" {
  export function createHash(algorithm: string): {
    update(data: string): { digest(encoding: string): string }
    digest(encoding: string): string
  }
}

declare module "node:crypto" {
  export function createHash(algorithm: string): {
    update(data: string): { digest(encoding: string): string }
    digest(encoding: string): string
  }
  export function randomUUID(): string
}

declare module "net" {
  interface Socket {
    on(event: string, callback: (...args: any[]) => void): Socket
    write(data: string): void
    destroy(): void
  }
  export function connect(path: string): Socket
}

declare module "node:module" {
  export function createRequire(from: string): (name: string) => any
}

interface ImportMeta {
  url: string
}
